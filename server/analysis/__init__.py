"""Analyse des parties avec un moteur d'échecs.

  engine.py     dialogue UCI avec Stockfish et réserve de moteurs
  positions.py  contrôle des positions reçues du navigateur
  openings.py   répertoire d'ouvertures (coups « théoriques »), lu dans openings.tsv
  review.py     appréciation des coups et précision, sans moteur
  analyst.py    orchestration : analyse en direct et bilans de partie
"""

from .analyst import Analyst
from .engine import EngineError, EnginePool, EngineUnavailable, find_engine

__all__ = ["Analyst", "EngineError", "EnginePool", "EngineUnavailable", "find_engine"]
