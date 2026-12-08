"""Répertoire d'ouvertures, pour reconnaître les coups « théoriques ».

Les lignes viennent de openings.tsv : un nom, puis les coups joués depuis la
position initiale. Toutes les positions traversées sont considérées comme
connues ; la dernière porte le nom de la ligne. Le répertoire est indexé par
position, donc les interversions de coups sont reconnues.

Le fichier est fabriqué par tools/build_openings.py à partir de la base
d'ouvertures de Lichess : pour l'enrichir, relancer cet outil.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

from ..rules import START_FEN, Move, Position

BOOK_FILE = Path(__file__).with_name("openings.tsv")


class OpeningBook:
    def __init__(self, lines):
        """`lines` : des couples (nom, coups en notation UCI séparés par des espaces).

        Les coups ne sont pas vérifiés : ceux du fichier l'ont été à sa fabrication.
        """
        # Clé de position -> nom de l'ouverture ("" si la position n'a pas de nom propre).
        self._names: dict[str, str] = {}
        start = Position.from_fen(START_FEN)
        reached: dict[str, Position] = {}  # coups joués -> position : un début commun n'est rejoué qu'une fois
        for name, moves in lines:
            position, played = start, ""
            for uci in moves.split():
                played += " " + uci
                following = reached.get(played)
                if following is None:
                    following = reached[played] = position.apply(Move.from_uci(uci))
                    self._names.setdefault(following.key(), "")
                position = following
            self._names[position.key()] = name

    @classmethod
    def from_file(cls, path: Path = BOOK_FILE) -> OpeningBook:
        rows = path.read_text(encoding="utf-8").splitlines()
        return cls(row.split("\t") for row in rows if row and not row.startswith("#"))

    def __len__(self) -> int:
        return len(self._names)

    def get(self, key: str) -> str | None:
        """Nom associé à une position connue, "" si elle n'en a pas, None si elle est inconnue."""
        return self._names.get(key)


@cache
def default_book() -> OpeningBook:
    return OpeningBook.from_file()
