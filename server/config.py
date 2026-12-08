"""Réglages du serveur."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8000"))

WEB_DIR = ROOT / "web"  # fichiers servis au navigateur
GAMES_FILE = ROOT / "data" / "games.json"  # parties terminées

REVIEWS_FILE = ROOT / "data" / "reviews.json"  # bilans d'analyse déjà calculés

PING_INTERVAL = 3.0  # secondes entre deux signaux de vie sur un flux d'événements
DISCONNECT_GRACE = 30.0  # secondes laissées à un joueur déconnecté pour revenir
MAX_BODY = 200_000  # taille maximale d'une requête, en octets (un PGN collé peut être long)

# --- Analyse (Stockfish) ---
ENGINE_PATH = os.environ.get("STOCKFISH")  # sinon, « stockfish » est cherché automatiquement
# Moteurs lancés en même temps au plus ; il en faut deux pour noter les coups
# du plateau pendant que l'analyse en direct tourne.
ENGINE_POOL = max(2, min(6, (os.cpu_count() or 2) // 2))
REVIEW_DEPTH = 16  # profondeur d'analyse de chaque position d'un bilan
REVIEW_TIME_MS = 2000  # temps maximal par position d'un bilan
REVIEW_WORKERS = 4  # positions d'un même bilan analysées en parallèle
LIVE_DEPTH = 24  # profondeur visée par l'analyse en direct
LIVE_TIME_MS = 20000  # temps maximal d'une analyse en direct
