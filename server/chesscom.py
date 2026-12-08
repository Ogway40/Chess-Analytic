"""Parties récentes d'un joueur de Chess.com, lues sur son API publique.

L'API ne demande ni compte ni clé : https://api.chess.com/pub/player/<pseudo>/games/…
On n'y fait que lire, et uniquement sur cette adresse : le pseudo reçu du
navigateur est contrôlé avant d'être placé dans l'URL.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
import zlib
from datetime import datetime, timezone

API = "https://api.chess.com/pub/player"
MAX_RESPONSE = 64 * 1024 * 1024  # un mois d'un joueur très actif pèse plusieurs Mo
MAX_MONTHS = 3  # mois d'archives consultés au plus pour réunir les parties demandées
_USERNAME = re.compile(r"[A-Za-z0-9_-]{3,25}")
_MONTH = re.compile(r"/games/(\d{4})/(\d{2})$")
# L'API refuse les requêtes sans « User-Agent » ; celui-ci ne dit rien de l'utilisateur.
_HEADERS = {"User-Agent": "chess-game-importer/1.0", "Accept": "application/json", "Accept-Encoding": "gzip"}


class ChessComError(Exception):
    """Chess.com n'a pas pu répondre ; `status` est le code HTTP à renvoyer au navigateur."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def fetch_json(url: str, timeout: float = 10.0) -> dict:
    """Télécharge un document JSON de l'API."""
    request = urllib.request.Request(url, headers=_HEADERS)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE + 1)
            if response.headers.get("Content-Encoding") == "gzip":
                raw = zlib.decompressobj(wbits=31).decompress(raw, MAX_RESPONSE + 1)
    except urllib.error.HTTPError as error:
        error.close()
        if error.code == 404:
            raise ChessComError("Ce joueur est introuvable sur Chess.com.", 404) from None
        if error.code == 429:
            raise ChessComError("Chess.com limite les requêtes : réessayez dans un instant.", 503) from None
        raise ChessComError(f"Chess.com a répondu par une erreur ({error.code}).") from None
    except (OSError, EOFError, zlib.error):  # réseau coupé, délai dépassé, réponse abîmée
        raise ChessComError("Chess.com est injoignable pour le moment.") from None
    if len(raw) > MAX_RESPONSE:
        raise ChessComError("La réponse de Chess.com est trop volumineuse.")
    try:
        data = json.loads(raw)
    except ValueError:
        raise ChessComError("Chess.com a renvoyé une réponse illisible.") from None
    if not isinstance(data, dict):
        raise ChessComError("Chess.com a renvoyé une réponse inattendue.")
    return data


class ChessCom:
    def __init__(self, fetch=fetch_json, cache_seconds: float = 60.0):
        self._fetch = fetch
        self._cache_seconds = cache_seconds
        self._cache: dict[str, tuple[float, dict]] = {}  # pseudo -> (heure, résultat)
        self._lock = threading.Lock()

    def recent_games(self, username, limit: int = 20) -> dict:
        """Les dernières parties d'échecs classiques du joueur, la plus récente en premier.

        Renvoie {"player", "games"} ; chaque partie porte son PGN, prêt à être importé.
        """
        name = username.strip() if isinstance(username, str) else ""
        if not _USERNAME.fullmatch(name):
            raise ChessComError("Pseudo Chess.com invalide (3 à 25 lettres, chiffres, _ ou -).", 400)
        key = name.lower()
        with self._lock:
            cached = self._cache.get(key)
        if cached and time.monotonic() - cached[0] < self._cache_seconds:
            return cached[1]

        archives = self._fetch(f"{API}/{key}/games/archives").get("archives")
        months = [found.groups() for url in archives or [] if isinstance(url, str) and (found := _MONTH.search(url))]
        games: list[dict] = []
        for year, month in sorted(months, reverse=True)[:MAX_MONTHS]:
            played = self._fetch(f"{API}/{key}/games/{year}/{month}").get("games")
            games += [view for game in played or [] if (view := _view(game, key))]
            if len(games) >= limit:
                break
        games.sort(key=lambda game: game["endedAt"], reverse=True)
        if games:  # le pseudo tel que Chess.com l'écrit (majuscules comprises)
            name = next((games[0][side] for side in ("white", "black") if games[0][side].lower() == key), name)
        result = {"player": name, "games": games[:limit]}
        with self._lock:
            if len(self._cache) > 100:
                self._cache.clear()
            self._cache[key] = (time.monotonic(), result)
        return result


def _view(game, player: str) -> dict | None:
    """Résumé d'une partie renvoyée par l'API, ou None si elle n'est pas importable."""
    try:
        if game["rules"] != "chess" or not isinstance(game["pgn"], str):
            return None
        white, black = game["white"], game["black"]
        result = "1-0" if white["result"] == "win" else "0-1" if black["result"] == "win" else "1/2-1/2"
        mine = white if str(white["username"]).lower() == player else black
        return {
            "url": str(game.get("url", "")),
            "white": str(white["username"]),
            "black": str(black["username"]),
            "whiteRating": white.get("rating"),
            "blackRating": black.get("rating"),
            "result": result,
            "outcome": "draw" if result == "1/2-1/2" else "win" if mine["result"] == "win" else "loss",
            "timeClass": str(game.get("time_class", "")),
            "endedAt": datetime.fromtimestamp(int(game["end_time"]), timezone.utc).isoformat(timespec="seconds"),
            "pgn": game["pgn"],
        }
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return None  # entrée incomplète : on l'ignore
