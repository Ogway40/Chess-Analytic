"""Réglages du serveur."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8000"))

WEB_DIR = ROOT / "web"  # fichiers servis au navigateur
GAMES_FILE = ROOT / "data" / "games.json"  # parties terminées

PING_INTERVAL = 3.0  # secondes entre deux signaux de vie sur un flux d'événements
DISCONNECT_GRACE = 30.0  # secondes laissées à un joueur déconnecté pour revenir
MAX_BODY = 4096  # taille maximale d'une requête, en octets
