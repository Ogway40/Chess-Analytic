"""Règles du jeu d'échecs, sans aucune dépendance au réseau."""

from .game import BLACK_WINS, DRAW, WHITE_WINS, Game, IllegalMove
from .notation import pgn, san
from .position import BLACK, START_FEN, WHITE, Move, Position, opponent

__all__ = [
    "BLACK",
    "BLACK_WINS",
    "DRAW",
    "START_FEN",
    "WHITE",
    "WHITE_WINS",
    "Game",
    "IllegalMove",
    "Move",
    "Position",
    "opponent",
    "pgn",
    "san",
]
