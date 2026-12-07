"""Une partie en cours entre deux joueurs du salon."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from .lobby import Player
from .rules import BLACK, WHITE, Game, opponent, pgn


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Match:
    def __init__(self, white: Player, black: Player):
        self.id = uuid.uuid4().hex[:12]
        self.game = Game()
        self.players = {WHITE: white, BLACK: black}
        self.names = {WHITE: white.name, BLACK: black.name}
        self.started_at = _now()
        self.ended_at: str | None = None

    def color_of(self, player: Player) -> str:
        return WHITE if self.players[WHITE] is player else BLACK

    def opponent_of(self, player: Player) -> Player:
        return self.players[opponent(self.color_of(player))]

    def close(self) -> None:
        self.ended_at = _now()

    def _base(self) -> dict:
        game = self.game
        return {
            "id": self.id,
            "white": self.names[WHITE],
            "black": self.names[BLACK],
            "startFen": game.start_fen,
            "moves": list(game.moves),
            "result": game.result,
            "reason": game.reason,
        }

    def view_for(self, player: Player) -> dict:
        """État de la partie tel qu'il est envoyé à l'un des deux joueurs."""
        game = self.game
        return {
            **self._base(),
            "status": "over" if game.over else "playing",
            "you": self.color_of(player),
            "turn": game.turn,
            "legalMoves": [move.uci() for move in game.legal_moves()],
            "opponentOnline": self.opponent_of(player).online,
        }

    def record(self) -> dict:
        """Partie terminée, telle qu'elle est enregistrée sur le disque."""
        game = self.game
        headers = {
            "Event": "Chess-Analytic",
            "Site": "?",
            "Date": self.started_at[:10].replace("-", "."),
            "Round": "-",
            "White": self.names[WHITE],
            "Black": self.names[BLACK],
            "Result": game.result,
        }
        return {
            **self._base(),
            "startedAt": self.started_at,
            "endedAt": self.ended_at,
            "pgn": pgn(headers, [move["san"] for move in game.moves], game.result),
        }
