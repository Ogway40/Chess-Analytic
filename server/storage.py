"""Persistance dans des fichiers JSON : parties terminées et bilans d'analyse.

Chaque partie est un dictionnaire autonome (joueurs, résultat, coups en UCI et
en SAN, FEN après chaque coup, PGN) : tout ce qu'il faut pour la rejouer ou
l'analyser sans repasser par le serveur de jeu. Les bilans sont rangés à part,
par identifiant de partie, pour ne pas alourdir la liste des parties.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path


def _read(path: Path, expected: type):
    """Lit un fichier JSON ; renvoie une valeur vide s'il est absent ou illisible."""
    if not path.exists():
        return expected()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, expected):
            raise ValueError("contenu inattendu")
        return data
    except (OSError, ValueError) as error:
        # On met le fichier illisible de côté plutôt que de l'écraser.
        backup = path.with_name(f"{path.name}.illisible-{int(time.time())}")
        os.replace(path, backup)
        print(f"[stockage] {path.name} illisible ({error}) ; copie gardée dans {backup.name}")
        return expected()


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, path)  # remplacement atomique


class GameStore:
    """Parties terminées, dans l'ordre où elles ont été jouées."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._games: list[dict] = _read(self.path, list)

    def add(self, game: dict) -> None:
        with self._lock:
            self._games.append(game)
            _write(self.path, self._games)

    def get(self, game_id: str) -> dict | None:
        with self._lock:
            return next((game for game in self._games if game["id"] == game_id), None)

    def summaries(self) -> list[dict]:
        """Liste allégée, de la partie la plus récente à la plus ancienne."""
        with self._lock:
            return [
                {
                    "id": game["id"],
                    "white": game["white"],
                    "black": game["black"],
                    "result": game["result"],
                    "reason": game["reason"],
                    "endedAt": game["endedAt"],
                    "moveCount": len(game["moves"]),
                    "source": game.get("source"),  # "chess.com", "lichess", "pgn" ; absent : jouée ici
                }
                for game in reversed(self._games)
            ]


class ReviewStore:
    """Bilans d'analyse déjà calculés, par identifiant de partie."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._reviews: dict[str, dict] = _read(self.path, dict)

    def get(self, game_id: str) -> dict | None:
        with self._lock:
            return self._reviews.get(game_id)

    def put(self, game_id: str, review: dict) -> None:
        with self._lock:
            self._reviews[game_id] = review
            try:
                _write(self.path, self._reviews)
            except OSError as error:
                print(f"[stockage] impossible d'enregistrer le bilan {game_id} : {error}")
