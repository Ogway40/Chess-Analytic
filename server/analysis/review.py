"""Bilan d'une partie : apprécie chaque coup à partir des évaluations du moteur.

Aucun moteur n'est appelé ici : `build_review` reçoit une évaluation par
position (avant le premier coup, puis après chacun) et en déduit, pour chaque
coup, une appréciation et une précision. Les règles sont volontairement
regroupées en haut du fichier pour être faciles à ajuster.

La méthode s'inspire de ce qui se fait couramment : on convertit l'évaluation
en chances de gain, et c'est la perte de chances de gain qui classe le coup.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace

from ..rules import START_FEN, WHITE, Move, Position, attackers, opponent, san_line
from .engine import Line
from .openings import OpeningBook, default_book

REVIEW_VERSION = 3  # à augmenter quand les règles changent : les bilans enregistrés sont refaits

# Appréciations, de la meilleure à la pire. L'ordre sert aussi à l'affichage.
LABELS = (
    "brilliant",  # sacrifice qui marche
    "great",  # le seul bon coup de la position
    "best",  # le premier choix du moteur, ou un coup qui le vaut
    "excellent",
    "good",
    "book",  # coup d'ouverture connu
    "forced",  # un seul coup légal
    "inaccuracy",
    "mistake",
    "miss",  # occasion manquée : un net avantage s'envole, sans que la position soit compromise
    "blunder",
)

# Perte de chances de gain (entre 0 et 1) tolérée pour chaque appréciation ;
# au-delà de la dernière limite, c'est une gaffe.
THRESHOLDS = (("excellent", 0.02), ("good", 0.05), ("inaccuracy", 0.08), ("mistake", 0.20))

WIN_SLOPE = 0.00368208  # raideur de la courbe qui convertit les centipions en chances de gain
BEST_LOSS = 0.005  # en dessous, le coup vaut le premier choix du moteur
SERIOUS_LOSS = 0.10  # à partir de là, le coup a vraiment coûté quelque chose
# Le répertoire d'ouvertures contient aussi des pièges et des lignes pour rire :
# un coup connu qui perd autant qu'une gaffe n'est pas un coup théorique.
BOOK_LIMIT = THRESHOLDS[-1][1]
GREAT_GAP = 0.15  # écart minimal avec le deuxième choix pour un « très bon coup »
MISS_CHANCE = 2 / 3  # chances de gain qu'offrait le meilleur coup pour parler d'une occasion…
MISS_FLOOR = 0.45  # …et celles qu'il faut garder pour ne l'avoir que manquée
SACRIFICE = 2  # matériel donné (en pions) pour parler de sacrifice : la qualité, ou une pièce contre un pion
SACRIFICE_PLIES = 4  # demi-coups de la suite du moteur pendant lesquels ce matériel ne doit pas être repris
SACRIFICE_EDGE = 0.02  # avance que le sacrifice doit avoir sur le meilleur autre coup
# Précision d'un joueur : chaque point que ses coups perdent en moyenne lui en coûte
# ACCURACY_STRETCH, après une marge qui laisse 100 à une partie presque parfaite.
ACCURACY_STRETCH = 2.6
ACCURACY_MARGIN = 3
ELO_CEILING = 3100  # Elo estimé pour une précision de 100…
ELO_RATE = 0.039  # …et part de cet Elo que retire chaque point de précision en moins
ELO_MOVES = 10  # coups qu'il faut avoir joués pour que l'estimation ait un sens
PIECE_VALUES = {"p": 1, "n": 3, "b": 3, "r": 5, "q": 9, "k": 100}
_START_KEY = Position.from_fen(START_FEN).key()


def win_probability(cp: int | None, mate: int | None) -> float:
    """Chances de gain des Blancs (0 à 1) pour un score donné de leur point de vue."""
    if mate is not None:
        return 1.0 if mate > 0 else 0.0
    return 1 / (1 + math.exp(-WIN_SLOPE * cp))


def move_accuracy(loss: float) -> float:
    """Précision d'un coup (0 à 100) selon les chances de gain qu'il a coûtées."""
    return max(0.0, min(100.0, 103.1668 * math.exp(-4.354 * loss) - 3.1669))


def player_accuracy(scores: list[float]) -> float | None:
    """Précision d'un joueur (0 à 100) à partir de celle de ses coups.

    C'est leur moyenne, étirée : telle quelle, elle est bien plus flatteuse que
    la précision que Chess.com publie pour les mêmes parties. Les deux réglages
    viennent de cette comparaison, faite sur des parties publiques.
    """
    if not scores:
        return None
    lost = 100 - sum(scores) / len(scores)
    return round(max(0.0, min(100.0, 100 + ACCURACY_MARGIN - ACCURACY_STRETCH * lost)), 1)


def estimated_elo(accuracy: float | None, moves: int, rating: int | None = None) -> int | None:
    """Niveau Elo que laisse deviner la précision d'un joueur, arrondi à 50 points.

    Plus un joueur est fort, plus il joue juste : l'estimation suit la précision
    (environ 1000 Elo à 71, 2000 à 89). Une seule partie en dit peu ; quand le
    classement du joueur est connu, l'estimation ne s'en éloigne donc qu'à moitié.
    """
    if accuracy is None or moves < ELO_MOVES:
        return None
    elo = ELO_CEILING * math.exp(-ELO_RATE * (100 - accuracy))
    if rating:
        elo = math.sqrt(elo * rating)
    return max(100, min(3000, 50 * round(elo / 50)))


@dataclass
class Evaluation:
    """Ce que le moteur pense d'une position."""

    win: float  # chances de gain des Blancs, de 0 à 1
    cp: int | None = None
    mate: int | None = None
    lines: list[Line] = field(default_factory=list)  # variantes, la meilleure en premier
    over: str | None = None  # "checkmate" ou "stalemate" s'il n'y a plus de coup

    @classmethod
    def from_lines(cls, lines: list[Line]) -> Evaluation:
        best = lines[0]
        return cls(win_probability(best.cp, best.mate), best.cp, best.mate, lines)

    @classmethod
    def finished(cls, position: Position) -> Evaluation:
        """Évaluation d'une position sans coup légal."""
        if position.in_check():  # le camp au trait est mat
            return cls(0.0 if position.turn == WHITE else 1.0, mate=0, over="checkmate")
        return cls(0.5, cp=0, over="stalemate")


def build_review(
    game: dict,
    evaluations: list[Evaluation],
    *,
    depth: int,
    engine: str,
    book: OpeningBook | None = None,
) -> dict:
    """Construit le bilan d'une partie enregistrée.

    `evaluations[i]` décrit la position avant le coup `i` ; il en faut donc une
    de plus que de coups.
    """
    book = default_book() if book is None else book
    evaluations = _back_up(game, evaluations)
    position = Position.from_fen(game["startFen"])
    in_book = position.key() == _START_KEY
    opening = None
    positions = [_position_view(position, evaluations[0])]
    moves = []
    movers = []  # couleur qui a joué chaque coup

    for index, record in enumerate(game["moves"]):
        before, after = evaluations[index], evaluations[index + 1]
        move = Move.from_uci(record["uci"])
        mover = position.turn
        legal_count = len(position.legal_moves())
        following = position.apply(move)

        def chances(win: float, mover: str = mover) -> float:
            return win if mover == WHITE else 1 - win

        best = before.lines[0] if before.lines else None
        second = before.lines[1] if len(before.lines) > 1 else None
        is_best = best is not None and best.pv[0] == record["uci"]
        win_best, win_played = chances(before.win), chances(after.win)
        loss = 0.0 if is_best else max(0.0, win_best - win_played)

        if in_book:
            name = book.get(following.key())
            if name is None or loss > BOOK_LIMIT:
                in_book = False  # la théorie s'arrête ici, et ne reprend pas
            elif name:
                opening = {"name": name, "ply": index + 1}

        if in_book:
            label, loss = "book", 0.0  # la théorie ne se discute pas
        elif legal_count == 1:
            label = "forced"
        else:
            label = _judge(
                is_best=is_best,
                loss=loss,
                win_best=win_best,
                win_played=win_played,
                win_second=chances(win_probability(second.cp, second.mate)) if second else None,
                sacrifice=lambda position=position, move=move, after=after: _sacrifice(position, move, after),
                missed_mate=not is_best and _missed_short_mate(best, after, mover),
            )

        verdict = {"class": label, "loss": round(loss, 4), "accuracy": round(move_accuracy(loss), 1)}
        if in_book and opening:
            verdict["opening"] = opening["name"]  # la variante dans laquelle ce coup théorique s'inscrit
        moves.append(verdict)
        movers.append(mover)
        positions.append(_position_view(following, after))
        position = following

    def summary(color: str) -> dict:
        """Précision, Elo estimé et décompte des appréciations d'un joueur (`White` ou `Black`)."""
        mine = [move for move, mover in zip(moves, movers) if (mover == WHITE) == (color == "White")]
        accuracy = player_accuracy([move["accuracy"] for move in mine])
        return {
            "accuracy": accuracy,
            "elo": estimated_elo(accuracy, len(mine), _rating(game, color)),
            "counts": {label: sum(move["class"] == label for move in mine) for label in LABELS},
        }

    return {
        "version": REVIEW_VERSION,
        "gameId": game["id"],
        "engine": engine,
        "depth": depth,
        "opening": opening,
        "positions": positions,
        "moves": moves,
        "white": summary("White"),
        "black": summary("Black"),
    }


# --- Appréciation d'un coup -----------------------------------------------------


def _back_up(game: dict, evaluations: list[Evaluation]) -> list[Evaluation]:
    """Reporte sur chaque position ce que le moteur a vu un demi-coup plus loin.

    L'évaluation qui suit un coup est plus fiable que celle qui le précède : elle
    voit plus loin. En remontant la partie depuis la fin, la valeur d'une
    position devient donc celle du coup joué ou, s'il vaut mieux, celle du
    meilleur autre coup proposé par le moteur. Ainsi la courbe ne bouge pas quand
    le meilleur coup est joué, et un premier choix du moteur nettement réfuté au
    coup suivant cède sa place au deuxième choix.
    """
    settled = list(evaluations)
    white_starts = Position.from_fen(game["startFen"]).turn == WHITE
    for index in range(len(game["moves"]) - 1, -1, -1):
        before, after = settled[index], settled[index + 1]
        by_white = white_starts == (index % 2 == 0)
        follows_engine = bool(before.lines) and before.lines[0].pv[0] == game["moves"][index]["uci"]
        others = before.lines[1:] if follows_engine else before.lines
        rival = Evaluation.from_lines(others) if others else None  # meilleur autre coup
        # Avance du meilleur autre coup sur le coup joué, du point de vue du joueur.
        gap = (rival.win - after.win) * (1 if by_white else -1) if rival else None
        if rival is None or gap <= 0:
            settled[index] = replace(before, win=after.win, cp=after.cp, mate=_mate_before(after, by_white))
        elif follows_engine and gap >= SERIOUS_LOSS:
            settled[index] = rival
        elif follows_engine:
            settled[index] = replace(before, win=rival.win, cp=rival.cp, mate=rival.mate)
    return settled


def _mate_before(after: Evaluation, by_white: bool) -> int | None:
    """Distance du mat un demi-coup plus tôt : un coup de plus si c'est le joueur qui mate."""
    if after.mate is None:
        return None
    mover_mates = (after.win == 1.0) == by_white
    return after.mate + (1 if by_white else -1) * mover_mates


def _judge(*, is_best, loss, win_best, win_played, win_second, sacrifice, missed_mate):
    """Appréciation d'un coup ; `sacrifice()` donne le matériel qu'il offre de plein gré."""
    if missed_mate:
        return "miss"
    if loss <= BEST_LOSS:
        label = "best"  # le premier choix du moteur, ou un coup qui ne coûte rien de plus
    else:
        label = next((name for name, limit in THRESHOLDS if loss <= limit), "blunder")

    if is_best:
        edge = None if win_second is None else win_best - win_second  # avance sur le meilleur autre coup
        # Brillant : un sacrifice qui tient et qui fait mieux que les coups simples,
        # sans que la partie soit déjà gagnée de toute façon.
        needed = edge is None or (edge >= SACRIFICE_EDGE and win_second < 0.9)
        if needed and win_played >= MISS_FLOOR and sacrifice() >= SACRIFICE:
            return "brilliant"
        # Très bon coup : le seul qui tient, tout autre coup coûtait cher.
        if edge is not None and edge >= GREAT_GAP:
            return "great"
    if label in ("best", "excellent"):
        return label

    # Occasion manquée : le joueur tenait un net avantage et le laisse filer par une
    # erreur, sans pour autant se retrouver en mauvaise posture.
    if label in ("mistake", "blunder") and win_best >= MISS_CHANCE and win_played >= MISS_FLOOR:
        return "miss"
    return label


def _missed_short_mate(best: Line | None, after: Evaluation, mover: str) -> bool:
    """Le joueur avait un mat en 5 coups au plus et n'a plus de mat après son coup."""
    if best is None or best.mate is None:
        return False
    mate_for_mover = best.mate if mover == WHITE else -best.mate
    if not 0 < mate_for_mover <= 5:
        return False
    still_mating = after.mate is not None and (after.win == 1.0) == (mover == WHITE)
    return not still_mating


def _material_won(position: Position, move: Move) -> int:
    """Matériel que le coup gagne sur-le-champ, en pions : une prise, une promotion."""
    target = position.board[move.dst]
    is_pawn = position.board[move.src].lower() == "p"
    if target is not None:
        won = PIECE_VALUES[target.lower()]
    else:
        won = 1 if is_pawn and move.src % 8 != move.dst % 8 else 0  # prise en passant
    if move.promotion:
        won += PIECE_VALUES[move.promotion.lower()] - 1  # le pion devient une pièce
    return won


def _sacrifice(position: Position, move: Move, after: Evaluation) -> int:
    """Matériel que le coup joué donne de plein gré, en pions.

    On suit la meilleure suite vue par le moteur après le coup : c'est un
    sacrifice si le joueur y reste en déficit, sa pièce prise et rien de repris
    dans les coups qui suivent (un échange ou une pièce aussitôt regagnée n'en
    est pas un). On retire ce qu'il aurait perdu quel que soit son coup : laisser
    sa tour quand le roi et la tour sont à la fourchette n'est pas un sacrifice.
    """
    balance = _material_won(position, move)
    current = position.apply(move)
    given = None  # déficit le plus faible constaté après chaque coup du joueur
    line = after.lines[0].pv[:SACRIFICE_PLIES] if after.lines else ()
    for ply, uci in enumerate(line, 1):
        reply = Move.from_uci(uci)
        if reply not in current.legal_moves():
            break
        won = _material_won(current, reply)
        balance += won if ply % 2 == 0 else -won
        current = current.apply(reply)
        if ply % 2 == 0 or ply == len(line):
            given = -balance if given is None else min(given, -balance)
    if given is None or given < SACRIFICE:
        return 0
    # Ce que le joueur laissait en prise de toute façon, quel que soit son coup.
    unavoidable = min(material_offered(position.apply(other)) - _material_won(position, other) for other in position.legal_moves())
    return given - max(0, unavoidable)


def exchange_gain(board: list[str | None], square: int, side: str) -> int:
    """Matériel que `side` gagne en engageant les échanges sur `square`.

    Chaque camp reprend avec sa pièce la moins chère et peut s'arrêter quand il
    le souhaite. Les clouages ne sont pas pris en compte.
    """
    board = board[:]
    target = board[square]
    if target is None:
        return 0
    at_stake = PIECE_VALUES[target.lower()]
    gains = []
    while True:
        sources = attackers(board, square, side)
        if not sources:
            break
        source = min(sources, key=lambda sq: PIECE_VALUES[board[sq].lower()])
        gains.append(at_stake)
        at_stake = PIECE_VALUES[board[source].lower()]
        board[square], board[source] = board[source], None
        side = opponent(side)
    result = 0
    for gain in reversed(gains):
        result = max(0, gain - result)
    return result


def material_offered(position: Position) -> int:
    """Plus gros gain matériel que le camp au trait obtient en prenant une pièce.

    Seules les prises légales comptent : une pièce attaquée par une pièce clouée
    n'est pas réellement en prise.
    """
    defender = opponent(position.turn)
    best = 0
    for capture in position.legal_moves():
        victim = position.board[capture.dst]
        if victim is None or PIECE_VALUES[victim.lower()] < 3:
            continue
        after = position.apply(capture)
        best = max(best, PIECE_VALUES[victim.lower()] - exchange_gain(after.board, capture.dst, defender))
    return best



# --- Mise en forme ----------------------------------------------------------------


def _position_view(position: Position, evaluation: Evaluation) -> dict:
    best = evaluation.lines[0] if evaluation.lines else None
    pv = san_line(position, list(best.pv), 10) if best else []
    return {
        "cp": evaluation.cp,
        "mate": evaluation.mate,
        "win": round(evaluation.win, 4),
        "over": evaluation.over,
        "best": {"uci": best.pv[0], "san": pv[0]} if pv else None,
        "pv": pv,
    }


def _rating(game: dict, color: str) -> int | None:
    """Classement du joueur (`White` ou `Black`) quand la partie importée l'indique."""
    found = re.search(rf'\[{color}Elo "(\d+)"\]', game.get("pgn") or "")
    return int(found.group(1)) if found else None
