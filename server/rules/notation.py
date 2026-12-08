"""Notation des coups (SAN), export et lecture d'une partie au format PGN."""

from __future__ import annotations

import re

from .position import FILES, Move, Position, parse_square, square_name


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


_SAN = re.compile(r"([KQRBN])?([a-h])?([1-8])?x?([a-h][1-8])(?:=?([QRBN]))?")  # "e8=Q" ou "e8Q"


def parse_san(position: Position, text: str, legal: list[Move] | None = None) -> Move:
    """Retrouve le coup légal désigné par une notation algébrique (ex. "Nbd2", "exd6", "O-O")."""
    if legal is None:
        legal = position.legal_moves()
    clean = text.rstrip("+#!?")
    board = position.board

    if clean in ("O-O", "O-O-O"):
        step = 2 if clean == "O-O" else -2
        matches = [m for m in legal if board[m.src].lower() == "k" and m.dst - m.src == step]
    else:
        found = _SAN.fullmatch(clean)
        if not found:
            raise ValueError(f"notation invalide : {text!r}")
        kind, file, rank, target, promotion = found.groups()
        matches = [
            m
            for m in legal
            if m.dst == parse_square(target)
            and board[m.src].lower() == (kind or "p").lower()
            and (file is None or FILES[m.src % 8] == file)
            and (rank is None or str(m.src // 8 + 1) == rank)
            and m.promotion == (promotion.lower() if promotion else None)
        ]
    if len(matches) != 1:
        raise ValueError(f"coup introuvable ou ambigu : {text!r}")
    return matches[0]


def san_line(position: Position, ucis: list[str], limit: int = 12) -> list[str]:
    """Traduit une suite de coups UCI en SAN, en s'arrêtant au premier coup illégal."""
    sans = []
    for uci in ucis[:limit]:
        legal = position.legal_moves()
        try:
            move = Move.from_uci(uci)
        except ValueError:
            break
        if move not in legal:
            break
        sans.append(san(position, move, legal))
        position = position.apply(move)
    return sans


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


_TAG = re.compile(r'\s*\[\s*(\w+)\s+"((?:[^"\\]|\\.)*)"\s*\]')
_COMMENT = re.compile(r"\{[^}]*\}|;[^\n]*")  # {commentaire} et ; jusqu'à la fin de la ligne
_VARIATION = re.compile(r"\([^()]*\)")
_NUMBER = re.compile(r"^\d+(?:\.+|…)")  # "12.", "12...", collé ou non au coup
_RESULTS = ("1-0", "0-1", "1/2-1/2", "*")
_CASTLING = {"0-0": "O-O", "0-0-0": "O-O-O"}


def read_pgn(text: str) -> tuple[dict[str, str], list[str]]:
    """Lit la première partie d'un PGN : renvoie ses en-têtes et ses coups (SAN).

    Seule la ligne principale est gardée : commentaires (dont les pendules
    « {[%clk 0:04:57]} » de Chess.com), variantes entre parenthèses et
    annotations « $1 » sont ignorés. La légalité des coups n'est pas vérifiée ici.
    """
    headers: dict[str, str] = {}
    cursor = 0
    while found := _TAG.match(text, cursor):
        headers[found.group(1)] = re.sub(r"\\(.)", r"\1", found.group(2))
        cursor = found.end()

    body = _COMMENT.sub(" ", text[cursor:])
    body = body.split("[", 1)[0]  # un crochet hors commentaire : c'est la partie suivante
    while True:
        body, removed = _VARIATION.subn(" ", body)
        if not removed:
            break

    sans = []
    for token in body.split():
        if token in _RESULTS:
            break
        token = _NUMBER.sub("", token)
        if not token or token.isdigit() or token.startswith("$") or token == "e.p.":
            continue
        clean = token.rstrip("+#!?")
        sans.append(_CASTLING.get(clean, clean) + token[len(clean) :])
    return headers, sans
