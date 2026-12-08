#!/usr/bin/env python3
"""Fabrique le répertoire d'ouvertures du serveur à partir de la base de Lichess.

La base (https://github.com/lichess-org/chess-openings, domaine public CC0)
donne, pour quelques milliers de variantes, un nom anglais et les coups qui y
mènent, dans cinq fichiers a.tsv … e.tsv. Ce script rejoue chaque ligne avec
les règles du projet, traduit le nom en français et écrit
server/analysis/openings.tsv, que le serveur n'a plus qu'à lire.

    python3 tools/build_openings.py dossier/des/fichiers/tsv

La traduction se fait par règles : « Najdorf Variation » devient « variante
Najdorf », « English Attack » « attaque anglaise ». Un mot absent des tables
ci-dessous est pris pour un nom propre et gardé tel quel.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.rules import START_FEN, Position, parse_san  # noqa: E402

OUTPUT = ROOT / "server" / "analysis" / "openings.tsv"
HEADER = """\
# Ouvertures connues : un nom, une tabulation, puis les coups depuis la position initiale.
# Fabriqué par tools/build_openings.py à partir de la base d'ouvertures de Lichess
# (https://github.com/lichess-org/chess-openings, domaine public CC0). Ne pas modifier à la main.
"""

M, F = "m", "f"

# Mot qui termine un nom anglais -> nom français qui le commence, et son genre.
HEADS = {
    "Attack": ("attaque", F),
    "Bind": ("étau", M),
    "Connection": ("connexion", F),
    "Counterattack": ("contre-attaque", F),
    "Countergambit": ("contre-gambit", M),
    "Defense": ("défense", F),
    "Extension": ("extension", F),
    "Folly": ("folie", F),
    "Formation": ("formation", F),
    "Gambit": ("gambit", M),
    "Game": ("partie", F),
    "Hybrid": ("hybride", M),
    "Invitation": ("invitation", F),
    "Line": ("ligne", F),
    "Mate": ("mat", M),
    "Move Order": ("ordre de coups", M),
    "Opening": ("ouverture", F),
    "Plan": ("plan", M),
    "Sacrifice": ("sacrifice", M),
    "System": ("système", M),
    "Transfer": ("transfert", M),
    "Trap": ("piège", M),
    "Unpin": ("déclouage", M),
    "Variation": ("variante", F),
}

# Mots qui ne servent de nom que précédés d'autre chose : « Accelerated Dragon ».
WEAK_HEADS = {
    "Dragon": ("dragon", M),
    "Exchange": ("échange", M),
    "Fianchetto": ("fianchetto", M),
    "Pteranodon": ("ptéranodon", M),
    "Pterodactyl": ("ptérodactyle", M),
    "Rat": ("rat", M),
}

# Sans nom à quoi se rattacher, un morceau est une variante : « Closed » -> « variante fermée ».
DEFAULT_HEAD = ("variante", F)

# Adjectifs au masculin : ils suivent le nom et s'accordent avec lui.
ADJECTIVES = {
    "Accelerated": "accéléré",
    "Accepted": "accepté",
    "American": "américain",
    "Arctic": "arctique",
    "Argentine": "argentin",
    "Argentinian": "argentin",
    "Armenian": "arménien",
    "Australian": "australien",
    "Austrian": "autrichien",
    "Baltic": "balte",
    "Basque": "basque",
    "Bavarian": "bavarois",
    "Berlin": "berlinois",
    "Bulgarian": "bulgare",
    "Catalan": "catalan",
    "Central": "central",
    "Chinese": "chinois",
    "Classical": "classique",
    "Closed": "fermé",
    "Compromised": "compromis",
    "Czech": "tchèque",
    "Danish": "danois",
    "Declined": "refusé",
    "Defensive": "défensif",
    "Deferred": "différé",
    "Delayed": "différé",
    "Dutch": "hollandais",
    "Dynamic": "dynamique",
    "Early": "précoce",
    "Eastern": "oriental",
    "English": "anglais",
    "Extended": "étendu",
    "Finnish": "finlandais",
    "Flexible": "flexible",
    "Florentine": "florentin",
    "Forgotten": "oublié",
    "French": "français",
    "German": "allemand",
    "Global": "global",
    "Hungarian": "hongrois",
    "Hyperaccelerated": "hyper-accéléré",
    "Icelandic": "islandais",
    "Immediate": "immédiat",
    "Improved": "amélioré",
    "Indian": "indien",
    "Inverted": "inversé",
    "Irish": "irlandais",
    "Italian": "italien",
    "Kazakh": "kazakh",
    "King's Indian": "est-indien",
    "Latvian": "letton",
    "Lithuanian": "lituanien",
    "Main": "principal",
    "Mediterranean": "méditerranéen",
    "Mexican": "mexicain",
    "Modern": "moderne",
    "Normal": "normal",
    "Norwegian": "norvégien",
    "Old Indian": "vieil-indien",
    "Open": "ouvert",
    "Original": "original",
    "Orthodox": "orthodoxe",
    "Polish": "polonais",
    "Portuguese": "portugais",
    "Positional": "positionnel",
    "Primitive": "primitif",
    "Queen's Indian": "ouest-indien",
    "Quiet": "calme",
    "Rare": "rare",
    "Reversed": "inversé",
    "Romanian": "roumain",
    "Russian": "russe",
    "Scandinavian": "scandinave",
    "Scotch": "écossais",
    "Siberian": "sibérien",
    "Sicilian": "sicilien",
    "Slav": "slave",
    "Slow": "lent",
    "Spanish": "espagnol",
    "Standard": "standard",
    "Swedish": "suédois",
    "Swiss": "suisse",
    "Symmetric": "symétrique",
    "Symmetrical": "symétrique",
    "Traditional": "traditionnel",
    "Ukrainian": "ukrainien",
    "Valencian": "valencien",
    "Vienna": "viennois",
    "Viennese": "viennois",
    "Western": "occidental",
    "Westphalian": "westphalien",
    "Yugoslav": "yougoslave",
}

# Adjectifs qui précèdent le nom : « Old Line » -> « ancienne ligne ».
BEFORE = {"Double": "double", "New": "nouveau", "Old": "ancien"}

# Féminins qui ne suivent pas les règles de `feminine`.
FEMININE = {"nouveau": "nouvelle", "standard": "standard", "vieil-indien": "vieille-indienne"}

# Compléments : ils suivent le nom sans s'accorder, « Exchange Variation » -> « variante d'échange ».
COMPLEMENTS = {
    "Advance": "d'avance",
    "Amazon": "de l'amazone",
    "Battery": "de la batterie",
    "Bayonet": "baïonnette",
    "Beginner's": "du débutant",
    "Bishop": "du fou",
    "Big Center": "du grand centre",
    "Bishop Check": "de l'échec du fou",
    "Bishop Sacrifice": "du sacrifice du fou",
    "Bishop's": "du fou",
    "Blockade": "du blocage",
    "Canard": "du canard",
    "Castling": "du roque",
    "Center": "du centre",
    "Center Holding": "du maintien du centre",
    "Check": "de l'échec",
    "Development": "du développement",
    "Double Fianchetto": "du double fianchetto",
    "Drunken Knight": "du cavalier ivre",
    "Dragon": "du dragon",
    "Elephant": "de l'éléphant",
    "Endgame": "de la finale",
    "Exchange": "d'échange",
    "Fianchetto": "du fianchetto",
    "Fishing Pole": "de la canne à pêche",
    "Flank": "de flanc",
    "Four Knights": "des quatre cavaliers",
    "Four Pawns": "des quatre pions",
    "Gambit": "du gambit",
    "Hedgehog": "du hérisson",
    "Hippopotamus": "de l'hippopotame",
    "Kangaroo": "du kangourou",
    "King": "du roi",
    "King's": "du roi",
    "King's Bishop": "du fou roi",
    "King's Bishop's": "du fou roi",
    "King's English": "anglaise du roi",
    "King's Fianchetto": "du fianchetto roi",
    "King's Gambit": "du gambit du roi",
    "King's Knight": "du cavalier roi",
    "King's Knight's": "du cavalier roi",
    "King March": "de la marche du roi",
    "King's Pawn": "du pion roi",
    "Kingside": "de l'aile roi",
    "Kingside Fianchetto": "du fianchetto roi",
    "Knight": "du cavalier",
    "Knight Sacrifice": "du sacrifice du cavalier",
    "Knight's Tour": "du tour du cavalier",
    "Knight's": "du cavalier",
    "Knights": "des cavaliers",
    "Lemming": "du lemming",
    "Lion": "du lion",
    "Noah's Ark": "de l'arche de Noé",
    "Pawn": "du pion",
    "Pawn Center": "du centre de pions",
    "Pawn Grab": "de la prise de pion",
    "Pawn Push": "de la poussée de pion",
    "Pawn Return": "du retour du pion",
    "Pawn Sacrifice": "du sacrifice de pion",
    "Pawn Storm": "de l'assaut de pions",
    "Pin": "du clouage",
    "Poisoned Pawn": "du pion empoisonné",
    "Pterodactyl": "du ptérodactyle",
    "Pyrenees": "des Pyrénées",
    "Queen": "de la dame",
    "Queen Fianchetto": "du fianchetto dame",
    "Queen's": "de la dame",
    "Queen's Bishop": "du fou dame",
    "Queen's Fianchetto": "du fianchetto dame",
    "Queen's Gambit": "du gambit dame",
    "Queen's Knight": "du cavalier dame",
    "Queen's Pawn": "du pion dame",
    "Queenside": "de l'aile dame",
    "Queenside Fianchetto": "du fianchetto dame",
    "Queenside Storm": "de l'assaut à l'aile dame",
    "Rat": "du rat",
    "Retreat": "de la retraite",
    "Rooks": "des tours",
    "Six Pawns": "des six pions",
    "Small Center": "du petit centre",
    "Snake": "du serpent",
    "Three Knights": "des trois cavaliers",
    "Three Pawn": "des trois pions",
    "Three Pawns": "des trois pions",
    "Two Knights": "des deux cavaliers",
    "Two Pawns": "des deux pions",
    "Vulture": "du vautour",
    "Wing": "de l'aile",
    "Zaire": "du Zaïre",
}

# Lieux : « Moscow Variation » -> « variante de Moscou ».
PLACES = {
    "Aachen": "Aix-la-Chapelle",
    "Amsterdam": "Amsterdam",
    "Belgrade": "Belgrade",
    "Brooklyn": "Brooklyn",
    "Brussels": "Bruxelles",
    "Budapest": "Budapest",
    "Buenos Aires": "Buenos Aires",
    "Cambridge Springs": "Cambridge Springs",
    "Carlsbad": "Carlsbad",
    "Chicago": "Chicago",
    "Cologne": "Cologne",
    "Copenhagen": "Copenhague",
    "Cracow": "Cracovie",
    "Dresden": "Dresde",
    "Edinburgh": "Édimbourg",
    "Frankfurt": "Francfort",
    "Hastings": "Hastings",
    "Leningrad": "Leningrad",
    "Lisbon": "Lisbonne",
    "London": "Londres",
    "Manhattan": "Manhattan",
    "Mar del Plata": "Mar del Plata",
    "Marienbad": "Marienbad",
    "Meran": "Meran",
    "Monte Carlo": "Monte-Carlo",
    "Montevideo": "Montevideo",
    "Moscow": "Moscou",
    "New England": "Nouvelle-Angleterre",
    "New York": "New York",
    "Paris": "Paris",
    "Prague": "Prague",
    "Riga": "Riga",
    "Rio de Janeiro": "Rio de Janeiro",
    "San Francisco": "San Francisco",
    "San Sebastian": "Saint-Sébastien",
    "Saragossa": "Saragosse",
    "Scheveningen": "Scheveningue",
    "Seville": "Séville",
    "St. Petersburg": "Saint-Pétersbourg",
    "Stockholm": "Stockholm",
    "Valencia": "Valence",
    "Venice": "Venise",
    "Warsaw": "Varsovie",
    "Zagreb": "Zagreb",
    "Zurich": "Zurich",
}

# Noms propres qui s'écrivent autrement en français.
NAMES = {
    "Chigorin": "Tchigorine",
    "Fried Liver": "Fegatello",
    "Korchnoi": "Kortchnoï",
    "Napoleon": "Napoléon",
    "St. George": "Saint-Georges",
    "and": "et",
    "Sveshnikov": "Svechnikov",
    "Taimanov": "Taïmanov",
    "Van't": "Van 't",
    "Yusupov": "Youssoupov",
}

# Préfixes : « Anti-Marshall » -> « anti-Marshall », « Semi-Slav » -> « semi-slave ».
PREFIXES = {"Anti": "anti", "Neo": "néo", "Pseudo": "pseudo", "Semi": "semi", "Ultra": "ultra"}
# Premiers éléments d'un adjectif composé : « Anglo-Indian » -> « anglo-indien ».
COMBINING = {"Anglo": "anglo", "Bogo": "bogo", "Czech": "tchéco", "Franco": "franco", "Nimzo": "nimzo"}

# Mots de fin qui qualifient tout ce qui précède : « Evans Gambit Accepted » -> « gambit Evans accepté ».
ENDINGS = ("Accepted", "Declined", "Deferred", "Reversed")

# Morceaux de noms qui ne se traduisent pas mot à mot.
WHOLE = {
    ".. a6 Sideline": "ligne secondaire ...a6",
    "Anti-Fried Liver Defense": "défense anti-Fegatello",
    "Anti-Queen's Indian System": "système anti-ouest-indien",
    "Berlin Wall": "mur de Berlin",
    "Berlin Wall Defense": "mur de Berlin",
    "Bradford Attack Variation": "variante de l'attaque Bradford",
    "Central Break": "rupture centrale",
    "Christiansen's Dream": "rêve de Christiansen",
    "Correspondence Refutation": "réfutation par correspondance",
    "Delayed .. Nc6": "...Nc6 différé",
    "Double Duck Formation": "formation Double Duck",
    "Double Grob": "double Grob",
    "Double Pawn Sacrifice": "double sacrifice de pion",
    "Double Spanish": "double espagnole",
    "Double-Dutch Gambit": "gambit double hollandais",
    "Dubov Italian": "italienne de Dubov",
    "Dubov Tarrasch": "Tarrasch de Dubov",
    "Early Deviations": "déviations précoces",
    "Early b3": "b3 précoce",
    "East Indian Defense": "défense indienne de l'Est",
    "Elephant Gambit": "gambit éléphant",
    "Endgame Offer": "offre de finale",
    "English Orangutan": "orang-outan anglais",
    "Extended Bishop Swap": "échange des fous étendu",
    "Fool's Mate": "mat du lion",
    "French Benoni": "Benoni française",
    "Full Symmetry": "symétrie complète",
    "Giuoco Pianissimo": "Giuoco Pianissimo",
    "Giuoco Piano": "Giuoco Piano",
    "Hippopotamus Defense": "défense hippopotame",
    "King's English": "variante anglaise du roi",
    "King's Head Opening": "ouverture King's Head",
    "King's Indian Attack": "attaque est-indienne",
    "King's Indian Defense": "défense est-indienne",
    "Kingside Fianchetto": "fianchetto roi",
    "Lasker Simul Special": "spéciale simultanée de Lasker",
    "Lesser Simagin (Spassky)": "petite Simagin (Spassky)",
    "Lion's Cave": "antre du lion",
    "Lion's Claw": "griffe du lion",
    "Lion's Jaw": "mâchoire du lion",
    "Long Whip": "long fouet",
    "Maltese Falcon": "faucon maltais",
    "Modern Variations": "variantes modernes",
    "Monkey's Bum": "Monkey's Bum",
    "Old Benoni": "vieille Benoni",
    "Old Indian Defense": "défense vieille-indienne",
    "Old Sicilian": "vieille sicilienne",
    "Paulsen Attack Variation": "variante de l'attaque Paulsen",
    "Prickly Pawn Pass System": "système Prickly Pawn Pass",
    "Pseudo Queen's Indian Defense": "pseudo-défense ouest-indienne",
    "Queen's Gambit": "gambit dame",
    "Queen's Gambit Accepted": "gambit dame accepté",
    "Queen's Gambit Declined": "gambit dame refusé",
    "Queen's Gambit Invitation": "invitation au gambit dame",
    "Queen's Indian Accelerated": "ouest-indienne accélérée",
    "Queen's Indian Defense": "défense ouest-indienne",
    "Queen's Pawn": "pion dame",
    "Rare Defenses": "défenses rares",
    "Rooks Swap Line": "ligne de l'échange des tours",
    "Ruy Lopez": "partie espagnole",
    "Sicilian Knight Variation": "variante du cavalier sicilien",
    "Sicilian Two Knights": "sicilienne des deux cavaliers",
    "Slav Indian": "indienne slave",
    "Spassky System3": "système Spassky",
    "Standard Development": "développement standard",
    "The Goblin": "le gobelin",
    "The Potato": "la patate",
    "The Squirrel": "l'écureuil",
    "The Walrus": "le morse",
    "The Whale": "la baleine",
    "Three Knights Opening": "partie des trois cavaliers",
    "Traditional Colle": "Colle traditionnel",
    "Wayward Queen Attack": "attaque Parham",
    "West Indian Defense": "défense indienne de l'Ouest",
    "with Max Lange Defense": "avec la défense Max Lange",
}

_FEMININE_ENDINGS = (("éen", "éenne"), ("ien", "ienne"), ("on", "onne"), ("el", "elle"), ("if", "ive"))
_MOVES = re.compile(r"(?:(?:\d+\.|\.\.|and|[KQRBN]?[a-h]?x?[a-h][1-8][+#]?)(?:\s+|$))+")


def feminine(adjective: str) -> str:
    if adjective in FEMININE:
        return FEMININE[adjective]
    if adjective.endswith("e"):
        return adjective
    for ending, replacement in _FEMININE_ENDINGS:
        if adjective.endswith(ending):
            return adjective[: -len(ending)] + replacement
    return adjective + "e"


def _term(text: str) -> tuple[str, str] | None:
    """Rôle et traduction d'un mot (ou d'un groupe de mots) présent dans les tables."""
    if text in BEFORE:
        return "before", BEFORE[text]
    if text in ADJECTIVES:
        return "adjective", ADJECTIVES[text]
    if text in COMPLEMENTS:
        return "complement", COMPLEMENTS[text]
    if text in PLACES:
        place = PLACES[text]
        return "complement", ("d'" if place[0] in "AÉEIOU" else "de ") + place
    if text in NAMES:
        return "name", NAMES[text]
    return None


def _word(token: str) -> tuple[str, str]:
    """Rôle et traduction d'un mot seul ; un mot inconnu est un nom propre."""
    known = _term(token)
    if known:
        return known
    first, hyphen, rest = token.partition("-")
    if hyphen:
        role, text = _word(rest)
        if first in PREFIXES:
            # « anti-Moscou » plutôt que « anti-de Moscou ».
            text = PLACES.get(rest, rest) if role == "complement" else text
            return ("adjective" if role == "adjective" else "name"), f"{PREFIXES[first]}-{text}"
        if role == "adjective":
            return "adjective", f"{COMBINING.get(first, first)}-{text}"
        return "name", "-".join(NAMES.get(piece, piece) for piece in token.split("-"))
    if token.endswith("'s"):
        return "name", token[:-2]  # « Petrov's Defense » -> « défense Petrov »
    return "name", token.removesuffix("'")


def _moves(text: str) -> str:
    """Des coups cités dans un nom : « .. d6 » -> « ...d6 », « Bc4 and h6 » -> « Bc4 et h6 »."""
    return text.replace(".. ", "...").replace(" and ", " et ")


def phrase(part: str) -> str:
    """Traduit un morceau de nom : « Two Knights Defense » -> « défense des deux cavaliers »."""
    if part in WHOLE:
        return WHOLE[part]
    if part.startswith("with "):
        return "avec " + _moves(part[5:])
    if _MOVES.fullmatch(part):
        return _moves(part)

    tokens = part.split()
    endings = []
    while len(tokens) > 1 and tokens[-1] in ENDINGS:
        endings.insert(0, ADJECTIVES[tokens.pop()])
    if " ".join(tokens[-2:]) in HEADS:
        (head, gender), tokens = HEADS[" ".join(tokens[-2:])], tokens[:-2]
    elif tokens[-1] in HEADS:
        (head, gender), tokens = HEADS[tokens[-1]], tokens[:-1]
    elif len(tokens) > 1 and tokens[-1] in WEAK_HEADS:
        (head, gender), tokens = WEAK_HEADS[tokens[-1]], tokens[:-1]
    else:
        head, gender = DEFAULT_HEAD

    found = {"before": [], "name": [], "complement": [], "adjective": []}
    index = 0
    while index < len(tokens):
        for size in (3, 2, 1):
            group = " ".join(tokens[index : index + size])
            known = _term(group) or (_word(group) if size == 1 else None)
            if known and index + size <= len(tokens):
                found[known[0]].append(known[1])
                index += size
                break

    agree = feminine if gender == F else str
    # En français l'adjectif le plus proche du nom vient en premier : l'ordre anglais s'inverse.
    words = [agree(word) for word in found["before"]] + [head] + found["name"] + found["complement"]
    words += [agree(word) for word in reversed(found["adjective"])] + [agree(word) for word in endings]
    return " ".join(words)


def french_name(name: str) -> str:
    """« Sicilian Defense: Najdorf Variation » -> « Défense sicilienne, variante Najdorf »."""
    text = ", ".join(phrase(part.strip()) for part in re.split("[:,]", name) if part.strip())
    return text[0].upper() + text[1:]


# --- Lecture de la base et écriture du répertoire ----------------------------------


def read_lines(folder: Path):
    """Les lignes de la base : (nom anglais, coups en notation algébrique)."""
    for path in sorted(folder.glob("*.tsv")):
        rows = path.read_text(encoding="utf-8").splitlines()
        if rows[0].split("\t") != ["eco", "name", "pgn"]:
            raise SystemExit(f"{path.name} : ce n'est pas un fichier de la base d'ouvertures de Lichess")
        for row in rows[1:]:
            _, name, pgn = row.split("\t")
            yield name, [token for token in pgn.split() if not token[0].isdigit()]


def to_uci(sans: list[str]) -> list[str]:
    """Rejoue une ligne depuis la position initiale ; lève ValueError au premier coup illégal."""
    position = Position.from_fen(START_FEN)
    moves = []
    for san in sans:
        move = parse_san(position, san)
        moves.append(move.uci())
        position = position.apply(move)
    return moves


def main(arguments: list[str]) -> int:
    if len(arguments) != 1:
        print(__doc__)
        return 2
    lines = sorted((to_uci(sans), french_name(name)) for name, sans in read_lines(Path(arguments[0])))
    if not lines:
        raise SystemExit("aucun fichier .tsv dans ce dossier")
    with OUTPUT.open("w", encoding="utf-8", newline="\n") as output:
        output.write(HEADER)
        for moves, name in lines:
            output.write(f"{name}\t{' '.join(moves)}\n")
    print(f"{len(lines)} ouvertures écrites dans {OUTPUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
