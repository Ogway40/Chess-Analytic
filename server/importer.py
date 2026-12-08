"""Import de parties jouées ailleurs (Chess.com, Lichess, un fichier…) à partir de leur PGN.

Une partie importée prend exactement la forme d'une partie jouée ici (voir
Match.record) : elle s'ouvre donc telle quelle dans le bilan et sur le plateau
d'analyse, sans que le reste du code ait à savoir d'où elle vient.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

from .analysis.positions import playable_position
from .rules import BLACK_WINS, DRAW, START_FEN, WHITE, WHITE_WINS, parse_san, pgn, read_pgn, san

MAX_PGN = 60_000  # caractères
MAX_MOVES = 800  # demi-coups

_RESULTS = (WHITE_WINS, BLACK_WINS, DRAW)
_STANDARD = ("", "standard", "chess", "from position")
_CHESSCOM_GAME = re.compile(r"chess\.com/game/(live|daily)/(\d+)")

# Fin de partie reconnue dans l'en-tête « Termination » ("X won by resignation",
# "Time forfeit"…). L'ordre compte : la première expression trouvée l'emporte.
_TERMINATIONS = (
    ("checkmate", "checkmate"),
    ("resign", "resignation"),
    ("abandon", "abandonment"),
    ("vs insufficient", "time_insufficient"),
    ("time", "time"),
    ("agreement", "agreement"),
    ("repetition", "repetition"),
    ("stalemate", "stalemate"),
    ("insufficient", "insufficient_material"),
    ("50", "fifty_moves"),
)


def game_from_pgn(text) -> dict:
    """Construit une partie enregistrable à partir d'un PGN ; lève ValueError s'il est inexploitable."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Le PGN est vide.")
    if len(text) > MAX_PGN:
        raise ValueError("Ce PGN est trop long.")
    headers, sans = read_pgn(text)
    if headers.get("Variant", "").lower() not in _STANDARD:
        raise ValueError("Seules les parties d'échecs classiques peuvent être importées.")
    if not sans:
        raise ValueError("Ce PGN ne contient aucun coup.")
    if len(sans) > MAX_MOVES:
        raise ValueError("Cette partie est trop longue.")

    position = playable_position(headers["FEN"]) if "FEN" in headers else playable_position(START_FEN)
    start_fen = position.fen()
    moves = []
    for text_move in sans:
        legal = position.legal_moves()
        try:
            move = parse_san(position, text_move, legal)
        except ValueError:
            number = position.fullmove
            dots = "." if position.turn == WHITE else "…"
            raise ValueError(f"Coup illisible ou illégal : {number}{dots} {text_move}") from None
        notation = san(position, move, legal)
        position = position.apply(move)
        moves.append({"uci": move.uci(), "san": notation, "fen": position.fen(), "check": position.in_check()})

    mated = not position.legal_moves() and position.in_check()
    stalemated = not position.legal_moves() and not position.in_check()
    result = headers.get("Result")
    if result not in _RESULTS:
        # Résultat absent : seule la position finale peut encore le donner.
        result = (BLACK_WINS if position.turn == WHITE else WHITE_WINS) if mated else DRAW if stalemated else "*"

    link = _link(headers)
    white, black = _name(headers.get("White"), "Blancs"), _name(headers.get("Black"), "Noirs")
    date = headers.get("UTCDate") or headers.get("Date") or ""
    started = _moment(date, headers.get("UTCTime") or headers.get("StartTime"))
    ended = _moment(headers.get("EndDate") or date, headers.get("EndTime") or headers.get("UTCTime"))
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return {
        "id": _identifier(link, white, black, date, moves),
        "white": white,
        "black": black,
        "startFen": start_fen,
        "moves": moves,
        "result": result,
        "reason": "checkmate" if mated else "stalemate" if stalemated else _reason(headers.get("Termination", "")),
        "startedAt": started or ended or now,
        "endedAt": ended or started or now,
        "pgn": _clean_pgn(headers, moves, result) if start_fen == START_FEN else text.strip(),
        "source": "chess.com" if "chess.com" in link else "lichess" if "lichess.org" in link else "pgn",
        "link": link or None,
    }


def _name(raw: str | None, default: str) -> str:
    name = " ".join((raw or "").split())[:30]
    return name if name and name != "?" else default


def _link(headers: dict[str, str]) -> str:
    """Adresse de la partie sur son site d'origine, si le PGN la donne."""
    for candidate in (headers.get("Link"), headers.get("Site")):
        if candidate and candidate.startswith("https://") and len(candidate) <= 200:
            return candidate
    return ""


def _moment(date: str | None, time: str | None) -> str | None:
    """Date PGN ("2026.12.08") et heure ("18:11:54") -> date ISO, ou None si la date est inconnue."""
    try:
        moment = datetime.strptime(f"{date} {time or '00:00:00'}", "%Y.%m.%d %H:%M:%S")
    except (TypeError, ValueError):
        return None
    return moment.replace(tzinfo=timezone.utc).isoformat(timespec="seconds")


def _reason(termination: str) -> str | None:
    lowered = termination.lower()
    return next((reason for words, reason in _TERMINATIONS if words in lowered), None)


def _identifier(link: str, white: str, black: str, date: str, moves: list[dict]) -> str:
    """Identifiant stable : la même partie importée deux fois n'est enregistrée qu'une fois."""
    found = _CHESSCOM_GAME.search(link)
    if found:
        return f"chesscom-{found.group(1)}-{found.group(2)}"
    summary = "|".join([white, black, date, *(move["uci"] for move in moves)])
    return "pgn-" + hashlib.sha1(summary.encode()).hexdigest()[:12]


def _clean_pgn(headers: dict[str, str], moves: list[dict], result: str) -> str:
    """PGN réécrit sans pendules ni commentaires, avec les en-têtes utiles."""
    kept = {name: headers.get(name, "?") for name in ("Event", "Site", "Date", "Round", "White", "Black")}
    kept["Result"] = result
    for name in ("WhiteElo", "BlackElo", "TimeControl", "Termination", "Link"):
        if name in headers:
            kept[name] = headers[name]
    return pgn(kept, [move["san"] for move in moves], result)
