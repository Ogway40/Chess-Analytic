"""Ce que le serveur sait faire : sessions, défis, coups, parties archivées.

Toutes les actions passent par `Service`, protégé par un verrou unique. Il
modifie l'état (salon, parties) puis pousse le nouvel état complet aux joueurs
concernés ; le navigateur n'a donc jamais à reconstruire un état à partir de
changements partiels.

Événements envoyés aux navigateurs :
  hello    {"name"}             la session est reconnue
  lobby    voir Lobby.view_for  joueurs connectés et défis
  game     voir Match.view_for  partie en cours ou tout juste terminée (ou null)
  archive  null                 la liste des parties enregistrées a changé (partie finie ou importée)
  bye      {"reason"}           le flux est fermé par le serveur
  analysis, review              résultats d'analyse, voir analysis/analyst.py
"""

from __future__ import annotations

import queue
import random
import re
import threading
import time
import traceback

from .analysis import Analyst, EngineError, EngineUnavailable
from .chesscom import ChessCom, ChessComError
from .config import DISCONNECT_GRACE
from .importer import game_from_pgn
from .lobby import Lobby, Player
from .matches import Match
from .rules import BLACK_WINS, WHITE, WHITE_WINS, IllegalMove
from .storage import GameStore

_NAME = re.compile(r"[\w .'\-]{1,20}")


class ServiceError(Exception):
    """Action refusée ; `status` est le code HTTP à renvoyer."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def clean_name(raw) -> str:
    name = " ".join(raw.split()) if isinstance(raw, str) else ""
    if not _NAME.fullmatch(name):
        raise ServiceError("Le pseudo doit faire 1 à 20 caractères : lettres, chiffres, espaces, . ' - _")
    return name


class Service:
    def __init__(
        self,
        store: GameStore,
        analyst: Analyst | None = None,
        chesscom: ChessCom | None = None,
        grace: float = DISCONNECT_GRACE,
    ):
        self.store = store
        self.analyst = analyst  # None : serveur lancé sans analyse
        self.chesscom = chesscom  # None : pas de recherche de parties sur Chess.com
        self.grace = grace
        self.lobby = Lobby()
        self.matches: dict[str, Match] = {}
        self._lock = threading.RLock()

    # --- Sessions ---------------------------------------------------------------

    def login(self, token, name) -> dict:
        if not isinstance(token, str) or not 16 <= len(token) <= 64:
            raise ServiceError("Session invalide.")
        with self._lock:
            player = self.lobby.players.get(token)
            if player is None:
                name = clean_name(name)
                player = self.lobby.by_name(name)
                if player is None:
                    player = self.lobby.add(token, name)
                elif player.online:
                    raise ServiceError("Ce pseudo est déjà utilisé par un joueur connecté.", 409)
                else:
                    # Le titulaire du pseudo est déconnecté : on reprend sa place
                    # (et sa partie en cours, s'il en a une).
                    self.lobby.rekey(player, token)
                player.offline_since = time.monotonic()
            return {"name": player.name}

    def logout(self, token) -> None:
        with self._lock:
            player = self.lobby.players.get(token) if isinstance(token, str) else None
            if player is not None:
                self._remove(player)

    def connect(self, token) -> tuple[int, queue.Queue]:
        """Ouvre le flux d'événements d'un joueur et lui envoie l'état courant."""
        with self._lock:
            player = self._player(token)
            if player.events is not None:
                # Un seul flux par joueur : le plus récent remplace l'ancien.
                player.events.put(("bye", {"reason": "replaced"}))
                player.events.put(None)
            player.events = queue.Queue()
            player.stream += 1
            player.offline_since = None
            player.send("hello", {"name": player.name})
            match = self.matches.get(player.match_id)
            player.send("game", match.view_for(player) if match else None)
            self._broadcast_lobby()
            self._refresh_opponent(player)
            return player.stream, player.events

    def disconnect(self, token, stream: int) -> None:
        """Le flux `stream` s'est fermé (onglet fermé, coupure réseau…)."""
        with self._lock:
            player = self.lobby.players.get(token)
            if player is None or player.stream != stream:
                return  # joueur parti, ou flux déjà remplacé par un plus récent
            player.events = None
            player.offline_since = time.monotonic()
            self.lobby.drop_challenges(player)
            self._stop_analysis(player)
            self._broadcast_lobby()
            self._refresh_opponent(player)

    def sweep(self) -> None:
        """Retire les joueurs déconnectés depuis trop longtemps."""
        with self._lock:
            now = time.monotonic()
            for player in list(self.lobby.players.values()):
                if player.offline_since is not None and now - player.offline_since > self.grace:
                    self._remove(player)

    def start_sweeper(self) -> None:
        def loop():
            while True:
                time.sleep(1)
                try:
                    self.sweep()
                except Exception:
                    traceback.print_exc()

        threading.Thread(target=loop, name="sweeper", daemon=True).start()

    # --- Défis ------------------------------------------------------------------

    def challenge(self, token, target_name) -> None:
        with self._lock:
            player = self._player(token)
            target = self.lobby.by_name(target_name) if isinstance(target_name, str) else None
            if target is None or not target.online:
                raise ServiceError("Ce joueur n'est plus connecté.", 404)
            if target is player:
                raise ServiceError("Impossible de se défier soi-même.")
            if player.match_id:
                raise ServiceError("Terminez d'abord votre partie.", 409)
            if target.match_id:
                raise ServiceError(f"{target.name} est déjà en partie.", 409)
            if self.lobby.find_challenge(target, player):
                self._start_match(target, player)  # défi croisé : la partie commence
            elif not self.lobby.find_challenge(player, target):
                self.lobby.add_challenge(player, target)
                self._send_lobby(player, target)

    def answer(self, token, challenge_id, accept: bool) -> None:
        """Accepte un défi reçu, ou le retire (refus par le destinataire, annulation par l'auteur)."""
        with self._lock:
            player = self._player(token)
            challenge = self.lobby.challenges.get(challenge_id) if isinstance(challenge_id, str) else None
            if challenge is None or player not in (challenge.sender, challenge.target):
                raise ServiceError("Ce défi n'existe plus.", 404)
            if not accept:
                del self.lobby.challenges[challenge.id]
                self._send_lobby(challenge.sender, challenge.target)
            elif challenge.target is player:
                self._start_match(challenge.sender, challenge.target)
            else:
                raise ServiceError("Ce défi ne vous est pas adressé.", 403)

    # --- Partie -----------------------------------------------------------------

    def move(self, token, uci) -> None:
        with self._lock:
            player, match = self._playing(token)
            if match.game.turn != match.color_of(player):
                raise ServiceError("Ce n'est pas votre tour.", 409)
            try:
                match.game.play(uci if isinstance(uci, str) else "")
            except IllegalMove as error:
                raise ServiceError(str(error)) from None
            if match.game.over:
                self._close_match(match)
            else:
                self._send_match(match)

    def resign(self, token) -> None:
        with self._lock:
            player, match = self._playing(token)
            self._forfeit(match, player, "resignation")

    # --- Parties enregistrées ---------------------------------------------------

    def archive(self) -> list[dict]:
        return self.store.summaries()

    def archived(self, game_id: str) -> dict:
        game = self.store.get(game_id)
        if game is None:
            raise ServiceError("Partie introuvable.", 404)
        return game

    # --- Import -----------------------------------------------------------------
    # Le réseau et la lecture du PGN se font hors du verrou.

    def chesscom_games(self, token, username) -> dict:
        """Dernières parties d'un joueur de Chess.com, chacune avec son PGN."""
        self._free_player(token)
        if self.chesscom is None:
            raise ServiceError("La recherche sur Chess.com n'est pas activée sur ce serveur.", 503)
        try:
            return self.chesscom.recent_games(username)
        except ChessComError as error:
            raise ServiceError(str(error), error.status) from None

    def import_pgn(self, token, pgn) -> dict:
        """Enregistre la partie décrite par un PGN et renvoie son identifiant."""
        self._free_player(token)
        try:
            game = game_from_pgn(pgn)
        except ValueError as error:
            raise ServiceError(str(error)) from None
        with self._lock:
            if self.store.get(game["id"]) is None:  # déjà importée : on rouvre la même
                try:
                    self.store.add(game)
                except OSError as error:
                    print(f"[stockage] impossible d'enregistrer la partie {game['id']} : {error}")
                for player in self.lobby.players.values():
                    player.send("archive", None)
        return {"id": game["id"]}

    # --- Analyse ----------------------------------------------------------------
    # Le moteur travaille hors du verrou : seule l'identification du joueur le prend.

    def analysis_status(self) -> dict:
        if self.analyst is None:
            return {"available": False, "engine": None}
        return self.analyst.status()

    def analysis_position(self, token, fen) -> dict:
        self._free_player(token)
        return self._analyse(lambda analyst: analyst.position(fen))

    def analysis_move(self, token, fen, uci) -> dict:
        self._free_player(token)
        return self._analyse(lambda analyst: analyst.play(fen, uci))

    def analysis_live(self, token, fen, lines) -> None:
        player = self._free_player(token)
        self._analyse(lambda analyst: analyst.start_live(player, fen, lines))

    def analysis_judge(self, token, fen, moves) -> dict:
        """Appréciation de chaque coup d'une ligne jouée sur le plateau, comme dans un bilan."""
        player = self._free_player(token)
        return self._analyse(lambda analyst: analyst.judge(player, fen, moves))

    def analysis_stop(self, token) -> None:
        """Arrête l'analyse en direct du joueur."""
        with self._lock:
            player = self._player(token)
        if self.analyst is not None:
            self.analyst.stop_live(player)

    def review(self, token, game_id, start: bool = True) -> dict:
        """Bilan d'une partie enregistrée : renvoyé s'il existe, lancé sinon."""
        with self._lock:
            player = self._player(token)
        game = self.archived(game_id if isinstance(game_id, str) else "")
        return self._analyse(lambda analyst: analyst.review(player, game, start))

    def _free_player(self, token) -> Player:
        """Le joueur, à condition qu'il ne soit pas en train de jouer : ni moteur ni import en partie."""
        with self._lock:
            player = self._player(token)
            if player.match_id:
                raise ServiceError("L'analyse est indisponible pendant une partie.", 409)
            return player

    def _analyse(self, action):
        if self.analyst is None:
            raise ServiceError("L'analyse n'est pas activée sur ce serveur.", 503)
        try:
            return action(self.analyst)
        except EngineUnavailable as error:
            raise ServiceError(str(error), 503) from None
        except EngineError as error:
            raise ServiceError(str(error), 502) from None
        except ValueError as error:
            raise ServiceError(str(error)) from None

    def _stop_analysis(self, player: Player) -> None:
        """Le joueur n'a plus droit au moteur (déconnexion, partie qui commence)."""
        if self.analyst is not None:
            self.analyst.release(player)

    # --- Rouages internes (verrou déjà pris) ------------------------------------

    def _player(self, token) -> Player:
        player = self.lobby.players.get(token) if isinstance(token, str) else None
        if player is None:
            raise ServiceError("Session expirée.", 401)
        return player

    def _playing(self, token) -> tuple[Player, Match]:
        player = self._player(token)
        match = self.matches.get(player.match_id)
        if match is None:
            raise ServiceError("Aucune partie en cours.", 409)
        return player, match

    def _start_match(self, first: Player, second: Player) -> None:
        if first.match_id or second.match_id:
            raise ServiceError("Ce joueur est déjà en partie.", 409)
        white, black = random.sample([first, second], 2)
        match = Match(white, black)
        self.matches[match.id] = match
        for player in (white, black):
            player.match_id = match.id
            self.lobby.drop_challenges(player)
            self._stop_analysis(player)  # plus de moteur une fois la partie lancée
        self._send_match(match)
        self._broadcast_lobby()

    def _forfeit(self, match: Match, loser: Player, reason: str) -> None:
        match.game.finish(BLACK_WINS if match.color_of(loser) == WHITE else WHITE_WINS, reason)
        self._close_match(match)

    def _close_match(self, match: Match) -> None:
        """Enregistre la partie terminée et libère les deux joueurs."""
        match.close()
        del self.matches[match.id]
        for player in match.players.values():
            player.match_id = None
        saved = False
        if match.game.moves:  # une partie sans aucun coup n'est pas conservée
            try:
                self.store.add(match.record())
                saved = True
            except OSError as error:
                print(f"[stockage] impossible d'enregistrer la partie {match.id} : {error}")
        self._send_match(match)
        self._broadcast_lobby()
        if saved:
            for player in self.lobby.players.values():
                player.send("archive", None)

    def _remove(self, player: Player) -> None:
        """Le joueur quitte le site ; une partie en cours est perdue par forfait."""
        match = self.matches.get(player.match_id)
        if match is not None:
            self._forfeit(match, player, "abandonment")
        self._stop_analysis(player)
        if player.events is not None:
            player.events.put(None)
            player.events = None
        self.lobby.remove(player)
        self._broadcast_lobby()

    def _send_match(self, match: Match) -> None:
        for player in match.players.values():
            player.send("game", match.view_for(player))

    def _refresh_opponent(self, player: Player) -> None:
        """Prévient l'adversaire que `player` vient de se connecter ou de se déconnecter."""
        match = self.matches.get(player.match_id)
        if match is not None:
            other = match.opponent_of(player)
            other.send("game", match.view_for(other))

    def _send_lobby(self, *players: Player) -> None:
        for player in players:
            player.send("lobby", self.lobby.view_for(player))

    def _broadcast_lobby(self) -> None:
        self._send_lobby(*self.lobby.players.values())
