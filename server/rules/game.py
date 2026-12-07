"""Une partie : la position courante, l'historique des coups et la fin de partie."""

from __future__ import annotations

from collections import Counter

from .notation import san
from .position import START_FEN, WHITE, Move, Position

WHITE_WINS, BLACK_WINS, DRAW = "1-0", "0-1", "1/2-1/2"


class IllegalMove(ValueError):
    """Coup refusé : mal formé, illégal, ou joué après la fin de la partie."""


class Game:
    def __init__(self, start_fen: str = START_FEN):
        self.start_fen = start_fen
        self.position = Position.from_fen(start_fen)
        # Un élément par demi-coup : {"uci", "san", "fen" (après le coup), "check"}.
        self.moves: list[dict] = []
        self.result: str | None = None
        self.reason: str | None = None
        self._seen = Counter([self.position.key()])
        self._legal: list[Move] | None = None

    @property
    def turn(self) -> str:
        return self.position.turn

    @property
    def over(self) -> bool:
        return self.result is not None

    def legal_moves(self) -> list[Move]:
        if self.over:
            return []
        if self._legal is None:
            self._legal = self.position.legal_moves()
        return self._legal

    def play(self, uci: str) -> dict:
        """Joue un coup donné en notation UCI (ex. "e2e4", "e7e8q")."""
        if self.over:
            raise IllegalMove("La partie est terminée.")
        try:
            move = Move.from_uci(uci)
        except ValueError:
            raise IllegalMove(f"Coup invalide : {uci}") from None
        legal = self.legal_moves()
        if move not in legal:
            raise IllegalMove(f"Coup illégal : {uci}")

        text = san(self.position, move, legal)
        self.position = self.position.apply(move)
        self._legal = None
        self._seen[self.position.key()] += 1
        record = {
            "uci": move.uci(),
            "san": text,
            "fen": self.position.fen(),
            "check": self.position.in_check(),
        }
        self.moves.append(record)
        self._detect_end()
        return record

    def finish(self, result: str, reason: str) -> None:
        """Termine la partie (abandon, forfait…) si elle ne l'est pas déjà."""
        if not self.over:
            self.result, self.reason = result, reason

    def _detect_end(self) -> None:
        position = self.position
        if not self.legal_moves():
            if position.in_check():
                # Le camp au trait est maté : c'est l'autre qui gagne.
                self.finish(BLACK_WINS if position.turn == WHITE else WHITE_WINS, "checkmate")
            else:
                self.finish(DRAW, "stalemate")
        elif position.insufficient_material():
            self.finish(DRAW, "insufficient_material")
        elif self._seen[position.key()] >= 3:
            self.finish(DRAW, "repetition")
        elif position.halfmove >= 100:
            self.finish(DRAW, "fifty_moves")
