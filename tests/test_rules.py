"""Tests des règles. Lancer avec : python3 -m unittest discover tests"""

import unittest

from server.rules import BLACK_WINS, DRAW, Game, IllegalMove, Position, pgn


def perft(position: Position, depth: int) -> int:
    """Nombre de suites légales de `depth` demi-coups (référence classique)."""
    moves = position.legal_moves()
    if depth == 1:
        return len(moves)
    return sum(perft(position.apply(move), depth - 1) for move in moves)


def play(*ucis: str, fen: str | None = None) -> Game:
    game = Game(fen) if fen else Game()
    for uci in ucis:
        game.play(uci)
    return game


class PerftTest(unittest.TestCase):
    """Compare le générateur de coups aux décomptes de référence publiés."""

    CASES = [
        ("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", [20, 400, 8902, 197281]),
        # « Kiwipete » : roques, clouages, prises en passant et promotions.
        ("r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1", [48, 2039, 97862]),
        ("8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1", [14, 191, 2812, 43238]),
        ("r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1", [6, 264, 9467]),
        ("rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8", [44, 1486, 62379]),
    ]

    def test_reference_counts(self):
        for fen, counts in self.CASES:
            position = Position.from_fen(fen)
            for depth, expected in enumerate(counts, start=1):
                with self.subTest(fen=fen, depth=depth):
                    self.assertEqual(perft(position, depth), expected)


class FenTest(unittest.TestCase):
    def test_round_trip(self):
        for fen, _ in PerftTest.CASES:
            self.assertEqual(Position.from_fen(fen).fen(), fen)

    def test_rejects_garbage(self):
        for fen in ("", "8/8/8/8/8/8/8/8 w - - 0 1", "rnbqkbnr/pppppppp/9/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"):
            with self.assertRaises(ValueError):
                Position.from_fen(fen)


class GameTest(unittest.TestCase):
    def test_fools_mate(self):
        game = play("f2f3", "e7e5", "g2g4", "d8h4")
        self.assertEqual([m["san"] for m in game.moves], ["f3", "e5", "g4", "Qh4#"])
        self.assertEqual((game.result, game.reason), (BLACK_WINS, "checkmate"))
        self.assertEqual(game.legal_moves(), [])
        with self.assertRaises(IllegalMove):
            game.play("a2a3")

    def test_illegal_moves_are_refused(self):
        game = Game()
        for uci in ("e2e5", "e7e5", "e1g1", "zz", "e2e4q"):
            with self.assertRaises(IllegalMove):
                game.play(uci)
        self.assertEqual(game.moves, [])

    def test_en_passant(self):
        game = play("e2e4", "a7a6", "e4e5", "d7d5")
        self.assertIn(" d6 ", game.position.fen())
        record = game.play("e5d6")
        self.assertEqual(record["san"], "exd6")
        self.assertTrue(record["fen"].startswith("rnbqkbnr/1pp1pppp/p2P4/8/8/8/PPPP1PPP/RNBQKBNR b"))

    def test_en_passant_square_only_when_capturable(self):
        self.assertIn(" - ", play("e2e4").position.fen())

    def test_castling(self):
        game = play("e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "f8c5", "e1g1")
        self.assertEqual(game.moves[-1]["san"], "O-O")
        self.assertTrue(game.moves[-1]["fen"].startswith("r1bqk1nr/pppp1ppp/2n5/2b1p3/2B1P3/5N2/PPPP1PPP/RNBQ1RK1 b kq"))

    def test_moving_a_rook_loses_the_right(self):
        game = play("h2h4", "a7a5", "h1h3", "a8a6", "h3h1", "a6a8")
        self.assertIn(" Qk ", game.position.fen())

    def test_promotion(self):
        game = play("a7a8n", fen="8/P6k/8/8/8/8/8/K7 w - - 0 1")
        self.assertEqual(game.moves[-1]["san"], "a8=N")
        self.assertTrue(game.moves[-1]["fen"].startswith("N7/"))

    def test_promotion_needs_a_piece(self):
        with self.assertRaises(IllegalMove):
            play("a7a8", fen="8/P6k/8/8/8/8/8/K7 w - - 0 1")

    def test_disambiguation(self):
        fen = "k7/8/8/8/8/8/8/KN3N2 w - - 0 1"
        self.assertEqual(play("b1d2", fen=fen).moves[-1]["san"], "Nbd2")
        fen = "7k/8/8/R7/8/8/8/R3K3 w - - 0 1"
        self.assertEqual(play("a1a3", fen=fen).moves[-1]["san"], "R1a3")

    def test_stalemate(self):
        game = play("c7b6", fen="k7/2Q5/2K5/8/8/8/8/8 w - - 0 1")
        self.assertEqual((game.result, game.reason), (DRAW, "stalemate"))

    def test_insufficient_material(self):
        game = play("b2a1", fen="8/8/8/8/8/8/1K5k/b7 w - - 0 1")
        self.assertEqual((game.result, game.reason), (DRAW, "insufficient_material"))

    def test_threefold_repetition(self):
        game = play("g1f3", "g8f6", "f3g1", "f6g8", "g1f3", "g8f6", "f3g1")
        self.assertFalse(game.over)
        game.play("f6g8")
        self.assertEqual((game.result, game.reason), (DRAW, "repetition"))

    def test_fifty_move_rule(self):
        game = play("a1b1", fen="7k/8/8/8/8/8/8/R6K w - - 99 80")
        self.assertEqual((game.result, game.reason), (DRAW, "fifty_moves"))

    def test_resignation_keeps_first_result(self):
        game = Game()
        game.finish(BLACK_WINS, "resignation")
        game.finish(DRAW, "stalemate")
        self.assertEqual((game.result, game.reason), (BLACK_WINS, "resignation"))


class PgnTest(unittest.TestCase):
    def test_export(self):
        game = play("f2f3", "e7e5", "g2g4", "d8h4")
        text = pgn({"White": 'Al "ice"', "Black": "Bob"}, [m["san"] for m in game.moves], game.result)
        self.assertEqual(text, '[White "Al \\"ice\\""]\n[Black "Bob"]\n\n1. f3 e5 2. g4 Qh4# 0-1\n')


if __name__ == "__main__":
    unittest.main()
