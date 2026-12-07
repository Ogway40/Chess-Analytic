"""Persistance des parties terminées dans un fichier JSON.

Chaque partie est un dictionnaire autonome (joueurs, résultat, coups en UCI et
en SAN, FEN après chaque coup, PGN) : tout ce qu'il faut pour la rejouer ou
l'analyser plus tard sans repasser par le serveur de jeu.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path


class GameStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._games: list[dict] = self._load()

    def _load(self) -> list[dict]:
        if not self.path.exists():
            return []
        try:
            games = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(games, list):
                raise ValueError("une liste de parties était attendue")
            return games
        except (OSError, ValueError) as error:
            # On met le fichier illisible de côté plutôt que de l'écraser.
            backup = self.path.with_name(f"{self.path.name}.illisible-{int(time.time())}")
            os.replace(self.path, backup)
            print(f"[stockage] {self.path.name} illisible ({error}) ; copie gardée dans {backup.name}")
            return []

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(json.dumps(self._games, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, self.path)  # remplacement atomique

    def add(self, game: dict) -> None:
        with self._lock:
            self._games.append(game)
            self._save()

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
                }
                for game in reversed(self._games)
            ]
