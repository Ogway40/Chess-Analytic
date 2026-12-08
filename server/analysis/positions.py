"""Contrôle des positions envoyées par le navigateur avant de les analyser.

Un moteur peut planter sur une position impossible : on vérifie donc la FEN,
on corrige ce qui peut l'être (roques, prise en passant incohérents) et on la
reconstruit nous-mêmes, sans jamais transmettre le texte reçu tel quel.
"""

from __future__ import annotations

from ..rules import WHITE, Position, opponent

# Droit de roque -> (case du roi, case de la tour).
_CASTLING = {"K": (4, 7), "Q": (4, 0), "k": (60, 63), "q": (60, 56)}


def playable_position(fen) -> Position:
    """Renvoie la position décrite par `fen`, ou lève ValueError si elle est injouable."""
    if not isinstance(fen, str) or len(fen) > 100:
        raise ValueError("Position invalide.")
    try:
        position = Position.from_fen(fen)
    except ValueError as error:
        raise ValueError(f"Position invalide : {error}.") from None
    board = position.board

    if any(board[square] in ("P", "p") for square in (*range(8), *range(56, 64))):
        raise ValueError("Position invalide : un pion ne peut pas être sur la première ou la dernière rangée.")
    for pieces in ("PNBRQK", "pnbrqk"):
        if sum(1 for piece in board if piece is not None and piece in pieces) > 16:
            raise ValueError("Position invalide : trop de pièces.")
    idle = opponent(position.turn)
    if position.is_attacked(position.king_square(idle), position.turn):
        raise ValueError("Position invalide : le camp qui vient de jouer est en échec.")

    castling = "".join(
        right
        for right, (king, rook) in _CASTLING.items()
        if right in position.castling
        and board[king] == ("K" if right.isupper() else "k")
        and board[rook] == ("R" if right.isupper() else "r")
    )
    return Position(
        board,
        position.turn,
        castling,
        position.ep if _en_passant_possible(position) else None,
        max(0, min(position.halfmove, 150)),
        max(1, min(position.fullmove, 9999)),
    )


def _en_passant_possible(position: Position) -> bool:
    """La case « en passant » correspond-elle à un pion qui vient d'avancer de deux cases ?"""
    square = position.ep
    if square is None:
        return False
    board = position.board
    if position.turn == WHITE:  # les Noirs viennent de jouer ...7-...5
        return square // 8 == 5 and board[square - 8] == "p" and board[square] is None and board[square + 8] is None
    return square // 8 == 2 and board[square + 8] == "P" and board[square] is None and board[square - 8] is None


def describe(position: Position) -> dict:
    """Ce dont le navigateur a besoin pour afficher une position et y jouer."""
    legal = position.legal_moves()
    check = position.in_check()
    over = None
    if not legal:
        over = "checkmate" if check else "stalemate"
    elif position.insufficient_material():
        over = "insufficient_material"
    return {
        "fen": position.fen(),
        "turn": position.turn,
        "check": check,
        "legalMoves": [move.uci() for move in legal],
        "over": over,
    }
