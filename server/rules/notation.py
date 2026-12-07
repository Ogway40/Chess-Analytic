"""Notation des coups (SAN) et export d'une partie au format PGN."""

from __future__ import annotations

from .position import FILES, Move, Position, square_name


def san(position: Position, move: Move, legal: list[Move] | None = None) -> str:
    """Notation algébrique de `move`, joué depuis `position` (ex. « Cf3 » -> "Nf3")."""
    board = position.board
    piece = board[move.src]
    kind = piece.lower()
    target = square_name(move.dst)

    if kind == "k" and abs(move.dst - move.src) == 2:
        text = "O-O" if move.dst > move.src else "O-O-O"
    elif kind == "p":
        # Un pion qui change de colonne prend toujours (y compris en passant).
        text = target if move.src % 8 == move.dst % 8 else f"{FILES[move.src % 8]}x{target}"
        if move.promotion:
            text += "=" + move.promotion.upper()
    else:
        if legal is None:
            legal = position.legal_moves()
        rivals = [
            other.src
            for other in legal
            if other.dst == move.dst and other.src != move.src and board[other.src] == piece
        ]
        origin = ""
        if rivals:
            if all(src % 8 != move.src % 8 for src in rivals):
                origin = FILES[move.src % 8]
            elif all(src // 8 != move.src // 8 for src in rivals):
                origin = str(move.src // 8 + 1)
            else:
                origin = square_name(move.src)
        capture = "x" if board[move.dst] is not None else ""
        text = kind.upper() + origin + capture + target

    after = position.apply(move)
    if after.in_check():
        text += "+" if after.legal_moves() else "#"
    return text


def pgn(headers: dict[str, str], sans: list[str], result: str | None, start_fullmove: int = 1) -> str:
    """Assemble un PGN à partir des en-têtes, des coups en SAN et du résultat."""
    lines = [f'[{name} "{_escape(value)}"]' for name, value in headers.items()]
    tokens = []
    for index, text in enumerate(sans):
        if index % 2 == 0:
            tokens.append(f"{start_fullmove + index // 2}.")
        tokens.append(text)
    tokens.append(result or "*")

    # Le PGN recommande des lignes de 80 caractères au plus.
    body, line = [], ""
    for token in tokens:
        if line and len(line) + 1 + len(token) > 80:
            body.append(line)
            line = token
        else:
            line = f"{line} {token}".strip()
    body.append(line)
    return "\n".join(lines) + "\n\n" + "\n".join(body) + "\n"


def _escape(value: str) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"')
