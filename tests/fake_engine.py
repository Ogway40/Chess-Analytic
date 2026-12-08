#!/usr/bin/env python3
"""Faux moteur UCI pour les tests : répond tout de suite, de façon prévisible.

Il propose les premiers coups légaux de la position, le premier à +30
centipions pour le camp au trait, les suivants 50 de moins à chaque rang.
Si la variable FAKE_ENGINE_WAIT est définie, il attend « stop » avant de répondre.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server.rules import Position  # noqa: E402


def say(text: str) -> None:
    print(text, flush=True)


def main() -> None:
    multipv = 1
    position = None
    for raw in sys.stdin:
        words = raw.split()
        if not words:
            continue
        command = words[0]
        if command == "uci":
            say("id name Faux Moteur 1.0")
            say("uciok")
        elif command == "isready":
            say("readyok")
        elif command == "setoption" and "MultiPV" in words:
            multipv = int(words[-1])
        elif command == "position":
            position = Position.from_fen(" ".join(words[2:]))
        elif command == "go":
            moves = [move.uci() for move in position.legal_moves()][:multipv]
            say("info string ligne sans importance")
            for rank, move in enumerate(moves, start=1):
                say(f"info depth 1 seldepth 1 multipv {rank} score cp 80 upperbound nodes 1 pv {move}")
                say(f"info depth 2 seldepth 2 multipv {rank} score cp {30 - 50 * (rank - 1)} nodes 9 pv {move}")
            if os.environ.get("FAKE_ENGINE_WAIT"):
                for pending in sys.stdin:
                    if pending.split() == ["stop"]:
                        break
            say(f"bestmove {moves[0] if moves else '(none)'}")
        elif command == "quit":
            return


if __name__ == "__main__":
    main()
