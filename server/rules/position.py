"""Position d'échecs : plateau, coups légaux et notation FEN.

Module autonome : il ne dépend ni du réseau ni du reste du serveur, ce qui
permet de le réutiliser tel quel pour de l'analyse. Les cases sont numérotées
de 0 (a1) à 63 (h8) ; les pièces sont des lettres FEN (majuscules pour les
Blancs, minuscules pour les Noirs).
"""

from __future__ import annotations

from dataclasses import dataclass

FILES = "abcdefgh"
START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

WHITE, BLACK = "w", "b"


def opponent(color: str) -> str:
    return BLACK if color == WHITE else WHITE


def color_of(piece: str) -> str:
    return WHITE if piece.isupper() else BLACK


def square_name(square: int) -> str:
    return FILES[square % 8] + str(square // 8 + 1)


def parse_square(name: str) -> int:
    if len(name) != 2 or name[0] not in FILES or name[1] not in "12345678":
        raise ValueError(f"case invalide : {name!r}")
    return FILES.index(name[0]) + 8 * (int(name[1]) - 1)


@dataclass(frozen=True, slots=True)
class Move:
    src: int
    dst: int
    promotion: str | None = None  # "q", "r", "b" ou "n"

    def uci(self) -> str:
        return square_name(self.src) + square_name(self.dst) + (self.promotion or "")

    @classmethod
    def from_uci(cls, text: str) -> Move:
        if len(text) not in (4, 5) or (len(text) == 5 and text[4] not in "qrbn"):
            raise ValueError(f"coup invalide : {text!r}")
        return cls(parse_square(text[:2]), parse_square(text[2:4]), text[4:] or None)


# --- Tables de déplacement, calculées une fois au chargement -----------------

_KNIGHT_STEPS = ((1, 2), (2, 1), (2, -1), (1, -2), (-1, -2), (-2, -1), (-2, 1), (-1, 2))
_KING_STEPS = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))
_ROOK_DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))
_BISHOP_DIRS = ((1, 1), (1, -1), (-1, 1), (-1, -1))


def _steps(square: int, deltas) -> tuple[int, ...]:
    file, rank = square % 8, square // 8
    return tuple(
        (rank + dr) * 8 + file + df
        for df, dr in deltas
        if 0 <= file + df < 8 and 0 <= rank + dr < 8
    )


def _ray(square: int, df: int, dr: int) -> tuple[int, ...]:
    file, rank = square % 8 + df, square // 8 + dr
    squares = []
    while 0 <= file < 8 and 0 <= rank < 8:
        squares.append(rank * 8 + file)
        file, rank = file + df, rank + dr
    return tuple(squares)


KNIGHT_TARGETS = [_steps(sq, _KNIGHT_STEPS) for sq in range(64)]
KING_TARGETS = [_steps(sq, _KING_STEPS) for sq in range(64)]
ROOK_RAYS = [tuple(_ray(sq, df, dr) for df, dr in _ROOK_DIRS) for sq in range(64)]
BISHOP_RAYS = [tuple(_ray(sq, df, dr) for df, dr in _BISHOP_DIRS) for sq in range(64)]

# Case de départ d'une tour -> droit de roque qui en dépend.
_ROOK_RIGHTS = {0: "Q", 7: "K", 56: "q", 63: "k"}


def attackers(board: list[str | None], square: int, by: str) -> list[int]:
    """Cases des pièces du camp `by` qui attaquent `square` sur ce plateau."""
    pawn, knight, bishop, rook, queen, king = "PNBRQK" if by == WHITE else "pnbrqk"
    found = [target for target in KNIGHT_TARGETS[square] if board[target] == knight]
    found += [target for target in KING_TARGETS[square] if board[target] == king]

    file = square % 8
    pawn_rank = square // 8 + (-1 if by == WHITE else 1)
    if 0 <= pawn_rank < 8:
        for pawn_file in (file - 1, file + 1):
            if 0 <= pawn_file < 8 and board[pawn_rank * 8 + pawn_file] == pawn:
                found.append(pawn_rank * 8 + pawn_file)

    for rays, slider in ((ROOK_RAYS[square], rook), (BISHOP_RAYS[square], bishop)):
        for ray in rays:
            for target in ray:
                piece = board[target]
                if piece is not None:
                    if piece == slider or piece == queen:
                        found.append(target)
                    break
    return found


class Position:
    """Une position figée. `apply` renvoie une nouvelle position."""

    __slots__ = ("board", "turn", "castling", "ep", "halfmove", "fullmove")

    def __init__(self, board, turn, castling, ep, halfmove, fullmove):
        self.board: list[str | None] = board
        self.turn: str = turn
        self.castling: str = castling  # sous-ensemble de "KQkq"
        self.ep: int | None = ep  # case de prise en passant
        self.halfmove: int = halfmove  # demi-coups depuis une prise ou un coup de pion
        self.fullmove: int = fullmove

    # --- FEN ------------------------------------------------------------------

    @classmethod
    def from_fen(cls, fen: str) -> Position:
        fields = fen.split()
        if len(fields) < 4:
            raise ValueError("FEN incomplète")
        rows = fields[0].split("/")
        if len(rows) != 8:
            raise ValueError("la FEN doit décrire 8 rangées")
        board: list[str | None] = [None] * 64
        for index, row in enumerate(rows):
            rank, file = 7 - index, 0
            for char in row:
                if char in "12345678":
                    file += int(char)
                elif char in "PNBRQKpnbrqk" and file < 8:
                    board[rank * 8 + file] = char
                    file += 1
                else:
                    raise ValueError(f"rangée FEN invalide : {row!r}")
            if file != 8:
                raise ValueError(f"rangée FEN invalide : {row!r}")
        if board.count("K") != 1 or board.count("k") != 1:
            raise ValueError("il faut exactement un roi par camp")
        if fields[1] not in (WHITE, BLACK):
            raise ValueError("trait invalide")
        castling = "" if fields[2] == "-" else fields[2]
        if any(char not in "KQkq" for char in castling):
            raise ValueError("droits de roque invalides")
        ep = None if fields[3] == "-" else parse_square(fields[3])
        counters = fields[4:6]
        if not all(counter.isdigit() for counter in counters):
            raise ValueError("compteurs de coups invalides")
        halfmove = int(counters[0]) if counters else 0
        fullmove = int(counters[1]) if len(counters) > 1 else 1
        return cls(board, fields[1], castling, ep, halfmove, fullmove)

    def _placement(self) -> str:
        rows = []
        for rank in range(7, -1, -1):
            row, empty = "", 0
            for piece in self.board[rank * 8 : rank * 8 + 8]:
                if piece is None:
                    empty += 1
                    continue
                if empty:
                    row += str(empty)
                    empty = 0
                row += piece
            rows.append(row + (str(empty) if empty else ""))
        return "/".join(rows)

    def key(self) -> str:
        """Identité de la position pour la règle de répétition."""
        ep = square_name(self.ep) if self.ep is not None else "-"
        return f"{self._placement()} {self.turn} {self.castling or '-'} {ep}"

    def fen(self) -> str:
        return f"{self.key()} {self.halfmove} {self.fullmove}"

    # --- Attaques ---------------------------------------------------------------

    def king_square(self, color: str) -> int:
        return self.board.index("K" if color == WHITE else "k")

    def is_attacked(self, square: int, by: str) -> bool:
        """La case est-elle attaquée par le camp `by` ?"""
        board = self.board
        pawn, knight, bishop, rook, queen, king = "PNBRQK" if by == WHITE else "pnbrqk"

        for target in KNIGHT_TARGETS[square]:
            if board[target] == knight:
                return True
        for target in KING_TARGETS[square]:
            if board[target] == king:
                return True

        # Un pion attaque en diagonale vers l'avant : on regarde d'où il viendrait.
        file = square % 8
        pawn_rank = square // 8 + (-1 if by == WHITE else 1)
        if 0 <= pawn_rank < 8:
            if file > 0 and board[pawn_rank * 8 + file - 1] == pawn:
                return True
            if file < 7 and board[pawn_rank * 8 + file + 1] == pawn:
                return True

        for rays, slider in ((ROOK_RAYS[square], rook), (BISHOP_RAYS[square], bishop)):
            for ray in rays:
                for target in ray:
                    piece = board[target]
                    if piece is not None:
                        if piece == slider or piece == queen:
                            return True
                        break
        return False

    def in_check(self) -> bool:
        """Le camp au trait est-il en échec ?"""
        return self.is_attacked(self.king_square(self.turn), opponent(self.turn))

    # --- Génération des coups ---------------------------------------------------

    def pseudo_legal_moves(self) -> list[Move]:
        """Coups qui respectent le déplacement des pièces, sans vérifier l'échec."""
        board, us = self.board, self.turn
        moves: list[Move] = []
        for square, piece in enumerate(board):
            if piece is None or color_of(piece) != us:
                continue
            kind = piece.lower()
            if kind == "p":
                self._pawn_moves(square, moves)
            elif kind == "n" or kind == "k":
                for target in (KNIGHT_TARGETS if kind == "n" else KING_TARGETS)[square]:
                    occupant = board[target]
                    if occupant is None or color_of(occupant) != us:
                        moves.append(Move(square, target))
            else:
                rays = ()
                if kind in "rq":
                    rays += ROOK_RAYS[square]
                if kind in "bq":
                    rays += BISHOP_RAYS[square]
                for ray in rays:
                    for target in ray:
                        occupant = board[target]
                        if occupant is None:
                            moves.append(Move(square, target))
                            continue
                        if color_of(occupant) != us:
                            moves.append(Move(square, target))
                        break
        self._castling_moves(moves)
        return moves

    def _pawn_moves(self, square: int, moves: list[Move]) -> None:
        board, us = self.board, self.turn
        file, rank = square % 8, square // 8
        forward = 1 if us == WHITE else -1
        start_rank, last_rank = (1, 7) if us == WHITE else (6, 0)
        next_rank = rank + forward

        def add(target: int) -> None:
            if next_rank == last_rank:
                moves.extend(Move(square, target, promo) for promo in "qrbn")
            else:
                moves.append(Move(square, target))

        ahead = next_rank * 8 + file
        if board[ahead] is None:
            add(ahead)
            if rank == start_rank and board[ahead + 8 * forward] is None:
                moves.append(Move(square, ahead + 8 * forward))

        for side in (-1, 1):
            if not 0 <= file + side < 8:
                continue
            target = next_rank * 8 + file + side
            occupant = board[target]
            if occupant is not None:
                if color_of(occupant) != us:
                    add(target)
            elif target == self.ep:
                moves.append(Move(square, target))

    def _castling_moves(self, moves: list[Move]) -> None:
        board, us = self.board, self.turn
        them = opponent(us)
        home = 4 if us == WHITE else 60
        short, long, rook = ("K", "Q", "R") if us == WHITE else ("k", "q", "r")

        def safe(*squares: int) -> bool:
            return not any(self.is_attacked(sq, them) for sq in squares)

        if (
            short in self.castling
            and board[home + 3] == rook
            and board[home + 1] is None
            and board[home + 2] is None
            and safe(home, home + 1, home + 2)
        ):
            moves.append(Move(home, home + 2))
        if (
            long in self.castling
            and board[home - 4] == rook
            and board[home - 1] is None
            and board[home - 2] is None
            and board[home - 3] is None
            and safe(home, home - 1, home - 2)
        ):
            moves.append(Move(home, home - 2))

    def legal_moves(self) -> list[Move]:
        us, them = self.turn, opponent(self.turn)
        legal = []
        for move in self.pseudo_legal_moves():
            after = self.apply(move)
            if not after.is_attacked(after.king_square(us), them):
                legal.append(move)
        return legal

    # --- Jouer un coup ----------------------------------------------------------

    def apply(self, move: Move) -> Position:
        """Renvoie la position après `move` (supposé pseudo-légal)."""
        board = self.board[:]
        us = self.turn
        piece = board[move.src]
        kind = piece.lower()
        captured = board[move.dst]
        board[move.src] = None
        ep = None

        if kind == "p":
            if move.dst == self.ep and captured is None and move.src % 8 != move.dst % 8:
                # Prise en passant : le pion pris n'est pas sur la case d'arrivée.
                behind = move.dst - 8 if us == WHITE else move.dst + 8
                captured = board[behind]
                board[behind] = None
            elif abs(move.dst - move.src) == 16:
                # On ne note la case « en passant » que si un pion adverse peut prendre.
                enemy_pawn = "p" if us == WHITE else "P"
                file = move.dst % 8
                if (file > 0 and board[move.dst - 1] == enemy_pawn) or (
                    file < 7 and board[move.dst + 1] == enemy_pawn
                ):
                    ep = (move.src + move.dst) // 2
            if move.promotion:
                piece = move.promotion.upper() if us == WHITE else move.promotion
        board[move.dst] = piece

        if kind == "k" and abs(move.dst - move.src) == 2:
            if move.dst > move.src:
                rook_from, rook_to = move.src + 3, move.src + 1
            else:
                rook_from, rook_to = move.src - 4, move.src - 1
            board[rook_to], board[rook_from] = board[rook_from], None

        castling = self.castling
        if castling:
            lost = ""
            if kind == "k":
                lost = "KQ" if us == WHITE else "kq"
            lost += _ROOK_RIGHTS.get(move.src, "") + _ROOK_RIGHTS.get(move.dst, "")
            if lost:
                castling = "".join(right for right in castling if right not in lost)

        halfmove = 0 if kind == "p" or captured is not None else self.halfmove + 1
        fullmove = self.fullmove + (1 if us == BLACK else 0)
        return Position(board, opponent(us), castling, ep, halfmove, fullmove)

    # --- Matériel ---------------------------------------------------------------

    def insufficient_material(self) -> bool:
        """Aucun des deux camps ne peut plus mater, quels que soient les coups."""
        bishop_colors = set()
        minors = 0
        for square, piece in enumerate(self.board):
            if piece is None or piece in "Kk":
                continue
            kind = piece.lower()
            if kind in "prq":
                return False
            minors += 1
            if kind == "b":
                bishop_colors.add((square % 8 + square // 8) % 2)
            else:
                bishop_colors.add(None)
        # Roi seul, une seule pièce mineure, ou uniquement des fous de même couleur.
        return minors <= 1 or (None not in bishop_colors and len(bishop_colors) == 1)
