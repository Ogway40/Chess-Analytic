"""Tests de l'analyse : notation, répertoire d'ouvertures, appréciation des coups, moteur."""

import os
import queue
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from server.analysis import Analyst, EnginePool, EngineUnavailable, find_engine
from server.analysis.engine import Line, UciEngine, parse_info
from server.analysis.openings import BOOK_FILE, OpeningBook, default_book
from server.analysis.positions import playable_position
from server.analysis.review import Evaluation, build_review, exchange_gain, material_offered, move_accuracy, win_probability
from server.rules import START_FEN, Game, Move, Position, parse_san, san, san_line
from server.service import Service, ServiceError
from server.storage import GameStore, ReviewStore

FAKE_ENGINE = [sys.executable, str(Path(__file__).with_name("fake_engine.py"))]
KIWIPETE = "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1"
ALICE, BOB = "a" * 16, "b" * 16


def play(*sans: str, fen: str = START_FEN) -> dict:
    """Joue des coups donnés en SAN et renvoie la partie telle qu'elle serait enregistrée."""
    game = Game(fen)
    for text in sans:
        game.play(parse_san(game.position, text).uci())
    return {"id": "test", "startFen": fen, "moves": game.moves}


def cp(score: int, *pv: str) -> Line:
    return Line(depth=12, cp=score, mate=None, pv=pv)


def evaluation(*lines: Line) -> Evaluation:
    return Evaluation.from_lines(list(lines))


class NotationTest(unittest.TestCase):
    def test_parse_san_round_trip(self):
        position = Position.from_fen(KIWIPETE)
        legal = position.legal_moves()
        for move in legal:
            self.assertEqual(parse_san(position, san(position, move, legal), legal), move)

    def test_parse_san_rejects_nonsense(self):
        position = Position.from_fen(START_FEN)
        for text in ("Ke2", "e5", "Nc6", "zz", "O-O"):
            with self.assertRaises(ValueError):
                parse_san(position, text)

    def test_san_line_stops_at_illegal_move(self):
        position = Position.from_fen(START_FEN)
        self.assertEqual(san_line(position, ["e2e4", "e7e5", "g1f3", "a1a8", "b8c6"]), ["e4", "e5", "Nf3"])


class OpeningBookTest(unittest.TestCase):
    def key(self, *sans: str) -> str:
        return Position.from_fen(play(*sans)["moves"][-1]["fen"]).key()

    def test_known_positions_are_named(self):
        book = default_book()
        self.assertGreater(len(book), 7000)  # positions connues
        self.assertEqual(book.get(self.key("e4", "e5", "Nf3", "Nc6", "Bb5")), "Partie espagnole")
        najdorf = self.key("e4", "c5", "Nf3", "d6", "d4", "cxd4", "Nxd4", "Nf6", "Nc3", "a6")
        self.assertEqual(book.get(najdorf), "Défense sicilienne, variante Najdorf")
        self.assertEqual(book.get(self.key("h4", "e5")), "")  # connue, sans nom propre
        self.assertIsNone(book.get(self.key("h4", "e5", "g4")))

    def test_transpositions_are_recognised(self):
        symmetrical = "Partie du pion dame, variante symétrique"  # d'ordinaire 1. d4 d5 2. Nf3 Nf6
        self.assertEqual(default_book().get(self.key("Nf3", "d5", "d4", "Nf6")), symmetrical)

    def test_every_line_of_the_file_is_legal(self):
        rows = [row.split("\t") for row in BOOK_FILE.read_text(encoding="utf-8").splitlines() if not row.startswith("#")]
        self.assertGreater(len(rows), 3000)
        start = Position.from_fen(START_FEN)
        checked = set()  # débuts de ligne déjà vérifiés
        for name, moves in rows:
            self.assertTrue(name)
            position, played = start, ""
            for uci in moves.split():
                played += " " + uci
                move = Move.from_uci(uci)
                if played not in checked:
                    self.assertIn(move, position.legal_moves(), f"{name} : {uci}")
                    checked.add(played)
                position = position.apply(move)


class PositionCheckTest(unittest.TestCase):
    def test_rejects_unplayable_positions(self):
        for fen in (
            "n'importe quoi",
            "P3k3/8/8/8/8/8/8/4K3 w - - 0 1",  # pion sur la dernière rangée
            "4k3/8/8/8/8/8/8/4K2r b - - 0 1",  # le roi blanc est en échec, mais c'est aux Noirs
            "4k3/8/8/8/8/8/8/4K3 w - - zéro 1",
            None,
            "x" * 200,
        ):
            with self.assertRaises(ValueError):
                playable_position(fen)

    def test_repairs_castling_and_en_passant(self):
        position = playable_position("4k3/8/8/8/8/8/8/4K2R w KQkq e6 0 1")
        self.assertEqual(position.fen(), "4k3/8/8/8/8/8/8/4K2R w K - 0 1")

    def test_keeps_a_real_en_passant_square(self):
        fen = "rnbqkbnr/ppp1pppp/8/3pP3/8/8/PPPP1PPP/RNBQKBNR w KQkq d6 0 3"
        self.assertEqual(playable_position(fen).fen(), fen)

    def test_never_passes_raw_text_through(self):
        position = playable_position(START_FEN + "\nquit\n")
        self.assertEqual(position.fen(), START_FEN)


class ExchangeTest(unittest.TestCase):
    def test_exchange_gain(self):
        board = Position.from_fen("4k3/8/2p5/3q4/4P3/8/8/4K3 w - - 0 1").board
        self.assertEqual(exchange_gain(board, 35, "w"), 8)  # le pion prend la dame, puis il est repris : 9 - 1
        defended_pawn = Position.from_fen("4k3/8/2p5/3p4/8/8/8/3QK3 w - - 0 1").board
        self.assertEqual(exchange_gain(defended_pawn, 35, "w"), 0)  # la dame ne prend pas un pion défendu

    def test_material_offered(self):
        hanging_queen = Position.from_fen("6k1/2p2ppp/3Q4/8/8/8/5PPP/6K1 b - - 0 1")
        self.assertEqual(material_offered(hanging_queen), 9)
        self.assertEqual(material_offered(Position.from_fen(START_FEN)), 0)


class ReviewTest(unittest.TestCase):
    def test_scores(self):
        self.assertAlmostEqual(win_probability(0, None), 0.5)
        self.assertEqual((win_probability(None, 3), win_probability(None, -1)), (1.0, 0.0))
        self.assertGreater(win_probability(300, None), 0.7)
        self.assertAlmostEqual(move_accuracy(0), 100, places=2)
        self.assertLess(move_accuracy(0.3), 30)
        self.assertEqual(move_accuracy(1), 0)

    def test_book_moves_and_opening_name(self):
        game = play("e4", "e5", "Nf3")
        same = evaluation(cp(30, "d2d4"), cp(20, "c2c4"))
        review = build_review(game, [same] * 4, depth=12, engine="test")
        self.assertEqual([move["class"] for move in review["moves"]], ["book", "book", "book"])
        self.assertEqual(review["opening"], {"name": "Ouverture du cavalier roi", "ply": 3})
        names = ["Partie du pion roi", "Partie du pion roi", "Ouverture du cavalier roi"]  # la variante, coup après coup
        self.assertEqual([move["opening"] for move in review["moves"]], names)
        self.assertEqual(review["white"]["counts"]["book"], 2)
        self.assertEqual(review["black"]["counts"]["book"], 1)

    def test_good_best_blunder_and_miss(self):
        game = play("h4", "e5", "g4", "a6")
        evaluations = [
            evaluation(cp(30, "e2e4"), cp(25, "d2d4")),  # départ
            evaluation(cp(-20, "e7e5"), cp(-15, "d7d5")),  # après 1.h4 : léger recul
            evaluation(cp(-20, "d2d4"), cp(-40, "e2e4")),  # après 1...e5, le meilleur coup
            evaluation(cp(-400, "d8h4"), cp(-60, "d7d5")),  # après 2.g4 : les Blancs s'effondrent
            evaluation(cp(0, "d2d4"), cp(-10, "e2e4")),  # après 2...a6 : les Noirs n'en profitent pas
        ]
        review = build_review(game, evaluations, depth=12, engine="test", book=OpeningBook([]))  # sans théorie
        self.assertEqual([move["class"] for move in review["moves"]], ["good", "best", "blunder", "miss"])
        self.assertEqual(review["positions"][3]["best"], {"uci": "d8h4", "san": "Qxh4"})
        self.assertEqual(review["moves"][1]["accuracy"], 100)
        self.assertLess(review["white"]["accuracy"], review["black"]["accuracy"])
        self.assertIsNone(review["opening"])

    def test_theory_stops_at_the_first_unknown_move(self):
        game = play("h4", "e5", "g4", "a6")
        same = evaluation(cp(30, "d2d4"), cp(20, "c2c4"))
        review = build_review(game, [same] * 5, depth=12, engine="test")
        self.assertEqual([move["class"] for move in review["moves"][:2]], ["book", "book"])
        self.assertNotIn("book", [move["class"] for move in review["moves"][2:]])
        self.assertEqual(review["opening"], {"name": "Ouverture Kádas", "ply": 1})
        self.assertNotIn("opening", review["moves"][2])

    def test_a_known_blunder_is_not_theory(self):
        game = play("f3", "e5", "g4", "Qh4#")  # le mat du lion figure dans le répertoire
        quiet = evaluation(cp(0, "a2a3"), cp(0, "a2a4"))
        mating = Evaluation.from_lines([Line(12, None, -1, ("d8h4",)), cp(-100, "d7d5")])
        mated = Evaluation.finished(Position.from_fen(game["moves"][-1]["fen"]))
        review = build_review(game, [quiet, quiet, quiet, mating, mated], depth=12, engine="test")
        self.assertEqual([move["class"] for move in review["moves"]], ["book", "book", "blunder", "great"])
        self.assertEqual(review["opening"], {"name": "Ouverture Barnes", "ply": 1})

    def test_forced_move(self):
        game = play("Kh2", fen="7k/8/8/8/8/7p/8/r6K w - - 0 1")  # échec : le roi n'a qu'une case
        review = build_review(game, [evaluation(cp(-900, "h1h2")), evaluation(cp(-900, "a1a2"))], depth=12, engine="test")
        self.assertEqual(review["moves"][0]["class"], "forced")
        self.assertEqual(review["positions"][1]["pv"], ["Ra2+"])

    def test_saving_an_attacked_piece_is_not_great(self):
        game = play("Qd4", fen="4k3/8/8/8/8/2p5/3Q4/4K3 w - - 0 1")  # la dame était attaquée par le pion
        before = evaluation(cp(600, "d2d4"), cp(-300, "e1e2"))
        review = build_review(game, [before, evaluation(cp(600, "e8e7"))], depth=12, engine="test")
        self.assertEqual(review["moves"][0]["class"], "best")

    def test_great_move_is_the_only_one_that_holds(self):
        game = play("Kd2", fen="4k3/8/8/8/8/8/8/3QK3 w - - 0 1")
        before = evaluation(cp(600, "e1d2"), cp(0, "e1e2"))
        review = build_review(game, [before, evaluation(cp(600, "e8e7"))], depth=12, engine="test")
        self.assertEqual(review["moves"][0]["class"], "great")

    def test_best_move_among_equals_is_just_best(self):
        game = play("Kd2", fen="4k3/8/8/8/8/8/8/3QK3 w - - 0 1")
        before = evaluation(cp(600, "e1d2"), cp(590, "e1e2"))
        review = build_review(game, [before, evaluation(cp(600, "e8e7"))], depth=12, engine="test")
        self.assertEqual(review["moves"][0]["class"], "best")

    def test_brilliant_move_is_a_sound_sacrifice(self):
        game = play("Qd6", fen="6k1/2p2ppp/8/8/8/8/5PPP/3Q2K1 w - - 0 1")
        before = evaluation(cp(300, "d1d6"), cp(100, "d1d2"))
        review = build_review(game, [before, evaluation(cp(300, "c7d6"))], depth=12, engine="test")
        self.assertEqual(review["moves"][0]["class"], "brilliant")

    def test_promotion_is_not_a_sacrifice(self):
        game = play("e8=Q+", fen="3r2k1/4P1pp/8/8/8/8/6PP/4R1K1 w - - 0 1")  # la dame sera échangée aussitôt
        before = evaluation(cp(300, "e7e8q"), cp(100, "g1f1"))
        review = build_review(game, [before, evaluation(cp(300, "d8e8"))], depth=12, engine="test")
        self.assertEqual(review["moves"][0]["class"], "best")

    def test_evaluations_are_backed_up_from_the_next_position(self):
        game = play("Kd2", "Ke7", fen="4k3/8/8/8/8/8/8/3QK3 w - - 0 1")
        start = evaluation(cp(600, "e1e2"), cp(590, "d1d4"))  # le moteur n'avait pas vu Kd2…
        middle = evaluation(cp(900, "e8e7"), cp(950, "e8f7"))
        review = build_review(game, [start, middle, evaluation(cp(900, "d1d4"))], depth=12, engine="test")
        self.assertEqual([move["class"] for move in review["moves"]], ["excellent", "best"])
        self.assertEqual([position["cp"] for position in review["positions"]], [900, 900, 900])  # …qui valait mieux

    def test_mate_distance_is_backed_up(self):
        game = play("Rd8#", fen="6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1")
        before = Evaluation.from_lines([Line(12, 800, None, ("d1d8",)), cp(500, "g1f1")])
        mated = Evaluation.finished(Position.from_fen(game["moves"][-1]["fen"]))
        review = build_review(game, [before, mated], depth=12, engine="test")
        self.assertEqual((review["positions"][0]["mate"], review["positions"][0]["cp"]), (1, None))

    def test_engine_first_choice_refuted_one_move_later(self):
        game = play("Kd2", fen="4k3/8/8/8/8/8/8/3QK3 w - - 0 1")
        before = evaluation(cp(600, "e1d2"), cp(500, "e1e2"))  # le moteur préférait Kd2…
        review = build_review(game, [before, evaluation(cp(0, "e8e7"))], depth=12, engine="test")  # …qui ne donne rien
        self.assertEqual(review["moves"][0]["class"], "blunder")
        self.assertEqual(review["positions"][0]["best"], {"uci": "e1e2", "san": "Ke2"})
        self.assertEqual(review["positions"][0]["cp"], 500)

    def test_missed_mate(self):
        game = play("Kf1", fen="6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1")
        before = Evaluation.from_lines([Line(12, None, 1, ("d1d8",)), cp(500, "g1f1")])
        review = build_review(game, [before, evaluation(cp(500, "g8f8"))], depth=12, engine="test")
        self.assertEqual(review["moves"][0]["class"], "miss")

    def test_checkmate_position(self):
        game = play("f3", "e5", "g4", "Qh4#")
        quiet = evaluation(cp(0, "a2a3"), cp(0, "a2a4"))
        mated = Evaluation.finished(Position.from_fen(game["moves"][-1]["fen"]))
        mating = Evaluation.from_lines([Line(12, None, -1, ("d8h4",)), cp(-100, "d7d5")])
        review = build_review(game, [quiet, quiet, quiet, mating, mated], depth=12, engine="test")
        self.assertEqual(review["positions"][-1], {"cp": None, "mate": 0, "win": 0.0, "over": "checkmate", "best": None, "pv": []})
        self.assertEqual(review["moves"][-1]["class"], "great")  # le seul coup qui gagne
        self.assertEqual(review["moves"][-1]["accuracy"], 100)
        self.assertEqual(review["black"]["counts"]["great"], 1)


class ParseInfoTest(unittest.TestCase):
    def test_scores_are_from_white_point_of_view(self):
        raw = "info depth 18 seldepth 33 multipv 2 score cp -211 nodes 380875 nps 717278 time 531 pv e2a6 h3g2"
        self.assertEqual(parse_info(raw, 1), (2, Line(18, -211, None, ("e2a6", "h3g2"))))
        self.assertEqual(parse_info(raw, -1)[1].cp, 211)
        self.assertEqual(parse_info("info depth 5 score mate 3 pv a1a8", -1), (1, Line(5, None, -3, ("a1a8",))))

    def test_ignores_everything_else(self):
        for raw in ("", "info string bonjour", "info depth 3 currmove e2e4", "info depth 0 score mate 0",
                    "info depth 9 multipv 1 score cp 12 lowerbound pv e2e4", "bestmove e2e4"):
            self.assertIsNone(parse_info(raw, 1))


class Listener:
    """Faux joueur : garde les événements qu'on lui envoie."""

    def __init__(self):
        self.events = queue.Queue()

    def send(self, event, data):
        self.events.put((event, data))

    def wait_for(self, predicate):
        while True:
            event, data = self.events.get(timeout=10)
            if predicate(data):
                return event, data


class FakeEngineTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.reviews = ReviewStore(Path(folder.name) / "reviews.json")
        self.analyst = Analyst(EnginePool(FAKE_ENGINE, size=2), self.reviews, review_workers=2)
        self.addCleanup(self.analyst.close)

    def test_search(self):
        engine = UciEngine(FAKE_ENGINE)
        self.addCleanup(engine.close)
        self.assertEqual(engine.name, "Faux Moteur 1.0")
        updates = []
        white = engine.search(START_FEN, depth=2, multipv=2, on_update=updates.append)
        self.assertEqual([(line.depth, line.cp) for line in white], [(2, 30), (2, -20)])
        self.assertEqual(len(updates), 2)
        black = engine.search("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1", depth=2)
        self.assertEqual([line.cp for line in black], [-30])  # +30 pour les Noirs = -30 pour les Blancs

    def test_missing_engine(self):
        analyst = Analyst(EnginePool(None, size=1), self.reviews)
        self.assertEqual(analyst.status(), {"available": False, "engine": None})
        with self.assertRaises(EngineUnavailable):
            analyst.start_live(Listener(), START_FEN)
        with self.assertRaises(EngineUnavailable):
            analyst.review(Listener(), play("e4"))
        with self.assertRaises(EngineUnavailable):
            analyst.judge(Listener(), START_FEN, ["e2e4"])

    def test_free_board(self):
        start = self.analyst.position(START_FEN)
        self.assertEqual((start["turn"], len(start["legalMoves"]), start["over"]), ("w", 20, None))
        played = self.analyst.play(START_FEN, "g1f3")
        self.assertEqual(played["move"]["san"], "Nf3")
        self.assertEqual(played["position"]["turn"], "b")
        with self.assertRaises(ValueError):
            self.analyst.play(START_FEN, "e2e5")
        mate = self.analyst.position("rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3")
        self.assertEqual((mate["over"], mate["legalMoves"]), ("checkmate", []))

    def test_live_analysis(self):
        listener = Listener()
        self.analyst.start_live(listener, START_FEN, lines=2)
        event, data = listener.wait_for(lambda data: data.get("done"))
        self.assertEqual((event, data["fen"], data["depth"]), ("analysis", START_FEN, 2))
        position = Position.from_fen(START_FEN)
        first, second = (move for move in position.legal_moves()[:2])  # ce que propose le faux moteur
        self.assertEqual(
            [(line["cp"], line["uci"], line["san"]) for line in data["lines"]],
            [(30, [first.uci()], [san(position, first)]), (-20, [second.uci()], [san(position, second)])],
        )
        self.assertAlmostEqual(data["lines"][0]["win"], win_probability(30, None), places=3)

    def test_live_analysis_can_be_stopped(self):
        analyst = Analyst(EnginePool(FAKE_ENGINE, size=1), self.reviews)  # un seul moteur
        self.addCleanup(analyst.close)
        first, second = Listener(), Listener()
        with mock.patch.dict(os.environ, {"FAKE_ENGINE_WAIT": "1"}):  # le moteur cherche jusqu'à « stop »
            analyst.start_live(first, START_FEN)
            first.wait_for(lambda data: "lines" in data)
            analyst.stop_live(first)
            # Le moteur n'est disponible pour un autre que si la première recherche s'est arrêtée.
            analyst.start_live(second, START_FEN)
            second.wait_for(lambda data: "lines" in data)
            analyst.stop_live(second)
        self.assertFalse(any(data.get("done") for _, data in list(first.events.queue)))

    def test_new_position_replaces_the_previous_search(self):
        listener = Listener()
        after_e4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
        self.analyst.start_live(listener, START_FEN)
        self.analyst.start_live(listener, after_e4)
        _, data = listener.wait_for(lambda data: data.get("done") and data["fen"] == after_e4)
        self.assertEqual(data["lines"][0]["cp"], -30)  # +30 pour les Noirs, vu des Blancs

    def test_review_is_computed_once_then_saved(self):
        game = play("h4", "e5", "g4", "Qxh4")
        listener = Listener()
        self.assertEqual(self.analyst.review(listener, game, start=False), {"status": "none"})
        started = self.analyst.review(listener, game)
        self.assertEqual((started["status"], started["total"]), ("running", 5))
        _, final = listener.wait_for(lambda data: "review" in data or "error" in data)
        review = final["review"]
        self.assertEqual((review["gameId"], len(review["moves"]), len(review["positions"])), ("test", 4, 5))
        self.assertEqual(review["engine"], "Faux Moteur 1.0")
        self.assertEqual(self.analyst.review(listener, game), {"status": "done", "review": review})
        self.assertEqual(ReviewStore(self.reviews.path).get("test"), review)  # relu depuis le disque

    def test_board_moves_are_judged_one_position_at_a_time(self):
        fen = "4k3/4p3/8/8/8/8/4P3/4K3 w - - 0 1"  # hors théorie
        start = Position.from_fen(fen)
        first = start.legal_moves()[0]  # le premier choix du faux moteur
        second_position = start.apply(first)
        expected, reply = second_position.legal_moves()[:2]  # la réponse jouée n'est pas celle du moteur
        third = second_position.apply(reply).legal_moves()[0]
        listener = Listener()
        with mock.patch.object(UciEngine, "search", autospec=True, side_effect=UciEngine.search) as search:
            judged = self.analyst.judge(listener, fen, [first.uci(), reply.uci()])
            self.assertEqual(search.call_count, 3)
            self.assertEqual([move["class"] for move in judged["moves"]], ["best", "inaccuracy"])
            self.assertEqual(judged["moves"][1]["best"], {"uci": expected.uci(), "san": san(second_position, expected)})
            self.assertIsNone(judged["opening"])
            longer = self.analyst.judge(listener, fen, [first.uci(), reply.uci(), third.uci()])
            self.assertEqual(search.call_count, 4)  # une seule position de plus à analyser
            self.assertEqual(len(longer["moves"]), 3)
            self.assertEqual(self.analyst.judge(listener, fen, []), {"opening": None, "moves": []})

        for line in (["e2e5"], ["pas un coup"], [None], "e2e3", [first.uci()] * 801):
            with self.assertRaises(ValueError):
                self.analyst.judge(listener, fen, line)
        with self.assertRaises(ValueError):
            self.analyst.judge(listener, "pas une position", [])

    def test_judging_reuses_what_a_review_has_seen(self):
        game = play("h4", "e5", "g4", "Qxh4")
        listener = Listener()
        self.analyst.review(listener, game)
        _, final = listener.wait_for(lambda data: "review" in data or "error" in data)
        with mock.patch.object(UciEngine, "search", autospec=True, side_effect=UciEngine.search) as search:
            judged = self.analyst.judge(listener, START_FEN, [move["uci"] for move in game["moves"]])
        self.assertEqual(search.call_count, 0)
        self.assertEqual([move["class"] for move in judged["moves"]], [move["class"] for move in final["review"]["moves"]])
        self.assertEqual(judged["opening"], final["review"]["opening"])

    def test_a_new_line_replaces_the_one_being_judged(self):
        fen = "4k3/4p3/8/8/8/8/4P3/4K3 w - - 0 1"
        first, other = (move.uci() for move in Position.from_fen(fen).legal_moves()[:2])
        listener, results = Listener(), []
        started, proceed = threading.Event(), threading.Event()
        search = self.analyst._search

        def slow_search(engine, position, cancelled=None):
            started.set()
            proceed.wait(5)
            return search(engine, position, cancelled)

        with mock.patch.object(self.analyst, "_search", slow_search):
            waiting = threading.Thread(target=lambda: results.append(self.analyst.judge(listener, fen, [first])))
            waiting.start()
            started.wait(5)
            release = threading.Timer(0.1, proceed.set)
            release.start()
            newer = self.analyst.judge(listener, fen, [other])  # remplace la demande en attente
            waiting.join(5)
            release.join()
        self.assertEqual(results, [{"replaced": True}])
        self.assertEqual(len(newer["moves"]), 1)


def wait_event(events, name, predicate=lambda data: True):
    """Attend sur le flux d'un joueur le prochain événement `name` qui convient."""
    while True:
        event, data = events.get(timeout=10)
        if event == name and predicate(data):
            return data


class ServiceAnalysisTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        analyst = Analyst(EnginePool(FAKE_ENGINE, size=2), ReviewStore(self.root / "reviews.json"))
        self.addCleanup(analyst.close)
        self.service = Service(GameStore(self.root / "games.json"), analyst)

    def join(self, token, name):
        self.service.login(token, name)
        return self.service.connect(token)[1]

    def start_match(self):
        """Alice défie Bob, qui accepte. Renvoie les jetons des Blancs et des Noirs."""
        alice, bob = self.join(ALICE, "Alice"), self.join(BOB, "Bob")
        self.service.challenge(ALICE, "Bob")
        self.service.answer(BOB, wait_event(bob, "lobby", lambda data: data["incoming"])["incoming"][0]["id"], True)
        white = ALICE if wait_event(alice, "game", bool)["you"] == "w" else BOB  # le premier « game » est vide
        return (white, BOB if white == ALICE else ALICE), alice, bob

    def status_of(self, action) -> int:
        with self.assertRaises(ServiceError) as caught:
            action()
        return caught.exception.status

    def test_free_board_with_live_analysis(self):
        events = self.join(ALICE, "Alice")
        self.assertTrue(self.service.analysis_status()["available"])
        self.assertEqual(len(self.service.analysis_position(ALICE, START_FEN)["legalMoves"]), 20)
        played = self.service.analysis_move(ALICE, START_FEN, "e2e4")
        self.assertEqual(played["move"]["san"], "e4")
        self.service.analysis_live(ALICE, played["position"]["fen"], 2)
        result = wait_event(events, "analysis", lambda data: data.get("done"))
        self.assertEqual((result["fen"], len(result["lines"])), (played["position"]["fen"], 2))
        self.service.analysis_stop(ALICE)
        line = Game(START_FEN)
        line.play("h2h4")
        line.play("e7e5")  # la théorie s'arrête ici
        choice = line.position.legal_moves()[0]  # le premier choix du faux moteur
        judged = self.service.analysis_judge(ALICE, START_FEN, ["h2h4", "e7e5", choice.uci()])
        self.assertEqual([move["class"] for move in judged["moves"]], ["book", "book", "best"])
        self.assertEqual([move["opening"] for move in judged["moves"]], ["Ouverture Kádas", "Ouverture Kádas", None])
        self.assertEqual(judged["moves"][2]["best"]["san"], san(line.position, choice))

        self.assertEqual(self.status_of(lambda: self.service.analysis_judge(ALICE, START_FEN, ["e2e5"])), 400)
        self.assertEqual(self.status_of(lambda: self.service.analysis_live(ALICE, "pas une position", 3)), 400)
        self.assertEqual(self.status_of(lambda: self.service.analysis_move(ALICE, START_FEN, "e2e5")), 400)
        self.assertEqual(self.status_of(lambda: self.service.analysis_position("z" * 16, START_FEN)), 401)

    def test_no_engine_during_a_match(self):
        (white, black), _, _ = self.start_match()
        for token in (white, black):
            self.assertEqual(self.status_of(lambda: self.service.analysis_live(token, START_FEN, 3)), 409)
            self.assertEqual(self.status_of(lambda: self.service.analysis_position(token, START_FEN)), 409)
            self.assertEqual(self.status_of(lambda: self.service.analysis_move(token, START_FEN, "e2e4")), 409)
            self.assertEqual(self.status_of(lambda: self.service.analysis_judge(token, START_FEN, ["e2e4"])), 409)
        self.service.resign(white)
        self.assertEqual(len(self.service.analysis_position(white, START_FEN)["legalMoves"]), 20)  # partie finie

    def test_review_of_a_saved_game(self):
        (white, black), alice, _ = self.start_match()
        for token, uci in ((white, "f2f3"), (black, "e7e5"), (white, "g2g4"), (black, "d8h4")):
            self.service.move(token, uci)
        game_id = self.service.archive()[0]["id"]

        self.assertEqual(self.service.review(ALICE, game_id, start=False), {"status": "none"})
        self.assertEqual(self.service.review(ALICE, game_id)["status"], "running")
        review = wait_event(alice, "review", lambda data: "review" in data or "error" in data)["review"]
        self.assertEqual((len(review["moves"]), review["positions"][-1]["over"]), (4, "checkmate"))
        self.assertEqual(self.service.review(BOB, game_id), {"status": "done", "review": review})
        self.assertEqual(self.status_of(lambda: self.service.review(ALICE, "inconnue")), 404)

    def test_server_without_engine(self):
        self.join(ALICE, "Alice")
        missing = Analyst(EnginePool(None, size=1), ReviewStore(self.root / "reviews.json"))
        for analyst in (missing, None):
            self.service.analyst = analyst
            self.assertEqual(self.service.analysis_status(), {"available": False, "engine": None})
            self.assertEqual(self.status_of(lambda: self.service.analysis_live(ALICE, START_FEN, 3)), 503)
            self.assertEqual(self.status_of(lambda: self.service.analysis_judge(ALICE, START_FEN, ["e2e4"])), 503)
        self.service.analyst = missing  # sans moteur, le plateau libre fonctionne quand même
        self.assertEqual(self.service.analysis_move(ALICE, START_FEN, "g1f3")["move"]["san"], "Nf3")


@unittest.skipUnless(find_engine(), "Stockfish n'est pas installé")
class StockfishTest(unittest.TestCase):
    def setUp(self):
        self.engine = UciEngine(find_engine())
        self.addCleanup(self.engine.close)

    def test_finds_mate_in_one(self):
        lines = self.engine.search("6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1", depth=8, multipv=2)
        self.assertEqual((lines[0].mate, lines[0].pv[0]), (1, "d1d8"))
        self.assertEqual(len(lines), 2)

    def test_black_advantage_is_negative(self):
        lines = self.engine.search("rnbqkbnr/pppppppp/8/8/8/8/PPPP1PPP/RNB1KBNR b KQkq - 0 1", depth=8)
        self.assertLess(lines[0].cp, -500)  # les Blancs n'ont plus de dame


if __name__ == "__main__":
    unittest.main()
