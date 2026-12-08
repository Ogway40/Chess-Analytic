"""Import de parties : lecture de PGN, client Chess.com (sans réseau) et service."""

import gzip
import json
import socket
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from server.analysis import Analyst, EnginePool
from server.chesscom import ChessCom, ChessComError, fetch_json
from server.importer import MAX_PGN, game_from_pgn
from server.rules import START_FEN, read_pgn
from server.service import Service, ServiceError
from server.storage import GameStore, ReviewStore

FAKE_ENGINE = [sys.executable, str(Path(__file__).with_name("fake_engine.py"))]
ALICE, BOB = "a" * 16, "b" * 16
MATE = ["e4", "e5", "Qh5", "Nc6", "Bc4", "Nf6", "Qxf7#"]


def chesscom_pgn(link="https://www.chess.com/game/live/123456789", **changes) -> str:
    """Un PGN tel que Chess.com le fournit, pendules comprises."""
    headers = {
        "Event": "Live Chess",
        "Site": "Chess.com",
        "Date": "2026.11.30",
        "Round": "-",
        "White": "Alpha",
        "Black": "Beta",
        "Result": "1-0",
        "UTCDate": "2026.11.30",
        "UTCTime": "18:11:54",
        "WhiteElo": "1500",
        "BlackElo": "1480",
        "TimeControl": "300",
        "Termination": "Alpha won by checkmate",
        "StartTime": "18:11:54",
        "EndDate": "2026.11.30",
        "EndTime": "18:13:02",
        "Link": link,
        **changes,
    }
    tags = "\n".join(f'[{name} "{value}"]' for name, value in headers.items())
    moves = (
        "1. e4 {[%clk 0:04:57.6]} 1... e5 {[%clk 0:04:58.3]} 2. Qh5 {[%clk 0:04:55]} 2... Nc6 {[%clk 0:04:51]} "
        "3. Bc4 {[%clk 0:04:50]} 3... Nf6 {[%clk 0:04:45]} 4. Qxf7# {[%clk 0:04:48]} 1-0"
    )
    return f"{tags}\n\n{moves}\n"


class ReadPgnTest(unittest.TestCase):
    def test_chesscom_game(self):
        headers, sans = read_pgn(chesscom_pgn())
        self.assertEqual(sans, MATE)
        self.assertEqual((headers["White"], headers["Link"]), ("Alpha", "https://www.chess.com/game/live/123456789"))

    def test_only_the_main_line_of_the_first_game(self):
        text = (
            '[White "Le \\"Roi\\""]\n\n'
            "1.e4 e5 2.Nf3 (2.f4 exf4 (2...d5 3.exd5)) 2...Nc6 $1 ; un commentaire 3. d4\n"
            "3.Bb5 a6!? {la variante [Morphy]} 4.Ba4 Nf6 5.0-0 Be7 1/2-1/2\n\n"
            '[Event "partie suivante"]\n\n1. d4 d5 *'
        )
        headers, sans = read_pgn(text)
        self.assertEqual(headers, {"White": 'Le "Roi"'})
        self.assertEqual(sans, ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6!?", "Ba4", "Nf6", "O-O", "Be7"])

    def test_moves_alone(self):
        self.assertEqual(read_pgn("1. e4 e5 2. Nf3"), ({}, ["e4", "e5", "Nf3"]))
        self.assertEqual(read_pgn("12... Kg7 13. Ra7+ *"), ({}, ["Kg7", "Ra7+"]))
        self.assertEqual(read_pgn("  \n"), ({}, []))


class GameFromPgnTest(unittest.TestCase):
    def test_chesscom_game_becomes_a_saved_game(self):
        game = game_from_pgn(chesscom_pgn())
        self.assertEqual(game["id"], "chesscom-live-123456789")
        self.assertEqual((game["white"], game["black"], game["result"], game["reason"]), ("Alpha", "Beta", "1-0", "checkmate"))
        self.assertEqual((game["source"], game["link"]), ("chess.com", "https://www.chess.com/game/live/123456789"))
        self.assertEqual((game["startedAt"], game["endedAt"]), ("2026-11-30T18:11:54+00:00", "2026-11-30T18:13:02+00:00"))
        self.assertEqual(game["startFen"], START_FEN)
        self.assertEqual([move["san"] for move in game["moves"]], MATE)
        last = game["moves"][-1]
        self.assertEqual((last["uci"], last["check"]), ("h5f7", True))
        self.assertTrue(last["fen"].startswith("r1bqkb1r/pppp1Qpp/2n2n2/4p3/2B1P3/8/PPPP1PPP/RNB1K1NR b"))
        self.assertNotIn("%clk", game["pgn"])
        self.assertIn("4. Qxf7# 1-0", game["pgn"])
        self.assertIn('[Link "https://www.chess.com/game/live/123456789"]', game["pgn"])

    def test_reason_comes_from_the_termination(self):
        cases = {
            "Alpha won by resignation": "resignation",
            "Alpha won on time": "time",
            "Time forfeit": "time",
            "Alpha won - game abandoned": "abandonment",
            "Game drawn by agreement": "agreement",
            "Game drawn by repetition": "repetition",
            "Game drawn by timeout vs insufficient material": "time_insufficient",
            "Game drawn by insufficient material": "insufficient_material",
            "Game drawn by 50-move rule": "fifty_moves",
            "Normal": None,
        }
        for termination, reason in cases.items():
            # Sans le dernier coup : la partie ne se termine plus par un mat.
            text = chesscom_pgn(Termination=termination).replace(" 4. Qxf7# {[%clk 0:04:48]}", "")
            self.assertEqual(game_from_pgn(text)["reason"], reason, termination)

    def test_same_game_same_identifier(self):
        first = game_from_pgn(chesscom_pgn(link="?"))
        again = game_from_pgn(chesscom_pgn(link="?", WhiteElo="1600"))
        other = game_from_pgn(chesscom_pgn(link="?", White="Gamma"))
        self.assertTrue(first["id"].startswith("pgn-"))
        self.assertEqual(first["id"], again["id"])
        self.assertNotEqual(first["id"], other["id"])
        self.assertEqual((first["source"], first["link"]), ("pgn", None))
        daily = game_from_pgn(chesscom_pgn(link="https://www.chess.com/game/daily/42"))
        self.assertEqual(daily["id"], "chesscom-daily-42")
        lichess = game_from_pgn(chesscom_pgn(link="?", Site="https://lichess.org/abcdefgh"))
        self.assertEqual((lichess["source"], lichess["link"]), ("lichess", "https://lichess.org/abcdefgh"))

    def test_bare_moves_and_missing_result(self):
        game = game_from_pgn("1. f3 e5 2. g4 Qh4#")
        self.assertEqual((game["white"], game["black"]), ("Blancs", "Noirs"))
        self.assertEqual((game["result"], game["reason"]), ("0-1", "checkmate"))
        self.assertEqual(game["startedAt"], game["endedAt"])
        unfinished = game_from_pgn("1. e4 e5 *")
        self.assertEqual((unfinished["result"], unfinished["reason"]), ("*", None))
        self.assertEqual(game_from_pgn("1. e4 d5 2. exd5 c6 3. dxc6 Nf6 4. cxb7 Qc7 5. bxa8Q")["moves"][-1]["uci"], "b7a8q")

    def test_game_from_a_position(self):
        fen = "7k/8/8/8/8/8/R7/K7 b - - 0 1"
        text = f'[SetUp "1"]\n[FEN "{fen}"]\n\n1... Kg7 2. Ra7+ Kf6 *'
        game = game_from_pgn(text)
        self.assertEqual((game["startFen"], len(game["moves"]), game["pgn"]), (fen, 3, text))
        self.assertEqual(game["moves"][1]["san"], "Ra7+")

    def test_unusable_pgn(self):
        for text, message in (
            ("", "vide"),
            (None, "vide"),
            ('[White "Alpha"]\n\n*', "aucun coup"),
            ("1. e4 e5 2. Ke3", "2. Ke3"),
            ("1. e4 Ke3", "1… Ke3"),
            ("1. e4 zz9", "1… zz9"),
            ('[Variant "Chess960"]\n\n1. e4 e5', "classiques"),
            ('[FEN "pas une position"]\n\n1. e4', "Position invalide"),
            ("1. e4 e5 " * (MAX_PGN // 9 + 1), "trop long"),
            ("1. Nf3 Nf6 2. Ng1 Ng8 " * 201, "trop longue"),
        ):
            with self.assertRaises(ValueError) as caught:
                game_from_pgn(text)
            self.assertIn(message, str(caught.exception))


def api_game(number, white, black, white_result, black_result, end_time, rules="chess") -> dict:
    link = f"https://www.chess.com/game/live/{number}"
    return {
        "url": link,
        "pgn": chesscom_pgn(link=link, White=white, Black=black),
        "end_time": end_time,
        "time_class": "blitz",
        "rules": rules,
        "white": {"username": white, "rating": 1500, "result": white_result},
        "black": {"username": black, "rating": 1480, "result": black_result},
    }


class FakeApi:
    """Tient lieu d'API Chess.com : mois d'archives -> parties."""

    def __init__(self, months: dict[str, list]):
        self.months = months
        self.calls: list[str] = []

    def __call__(self, url: str) -> dict:
        self.calls.append(url)
        if not url.startswith("https://api.chess.com/pub/player/alpha/games/"):
            raise ChessComError("Ce joueur est introuvable sur Chess.com.", 404)
        if url.endswith("/archives"):
            return {"archives": [f"https://api.chess.com/pub/player/alpha/games/{month}" for month in self.months]}
        return {"games": self.months[url.split("/games/")[1]]}


def sample_api() -> FakeApi:
    return FakeApi(
        {
            "2026/09": [api_game(1, "Alpha", "Old", "win", "resigned", 1_788_000_000)],
            "2026/10": [
                api_game(2, "Alpha", "Beta", "win", "checkmated", 1_791_000_000),
                api_game(3, "Gamma", "Alpha", "win", "timeout", 1_791_000_100),
            ],
            "2026/11": [
                api_game(4, "Alpha", "Delta", "agreed", "agreed", 1_793_000_000),
                api_game(5, "Alpha", "Fischer", "win", "resigned", 1_793_000_200, rules="chess960"),
                {"rules": "chess", "url": "entrée incomplète"},
                api_game(6, "Epsilon", "Alpha", "checkmated", "win", 1_793_000_300),
            ],
        }
    )


class ChessComTest(unittest.TestCase):
    def test_recent_games_newest_first(self):
        api = sample_api()
        found = ChessCom(fetch=api).recent_games(" ALPHA ", limit=3)
        self.assertEqual(found["player"], "Alpha")
        self.assertEqual([game["url"][-1] for game in found["games"]], ["6", "4", "3"])
        self.assertEqual([game["outcome"] for game in found["games"]], ["win", "draw", "loss"])
        self.assertEqual([game["result"] for game in found["games"]], ["0-1", "1/2-1/2", "1-0"])
        newest = found["games"][0]
        self.assertEqual((newest["white"], newest["black"], newest["whiteRating"]), ("Epsilon", "Alpha", 1500))
        self.assertEqual((newest["timeClass"], newest["endedAt"]), ("blitz", "2026-10-26T07:38:20+00:00"))
        self.assertEqual(game_from_pgn(newest["pgn"])["id"], "chesscom-live-6")
        # Le mois le plus récent ne suffisait pas : le précédent a été lu, pas plus.
        self.assertEqual([url.split("/games/")[1] for url in api.calls], ["archives", "2026/11", "2026/10"])

    def test_answers_are_cached(self):
        api = sample_api()
        client = ChessCom(fetch=api)
        self.assertEqual(client.recent_games("alpha"), client.recent_games("Alpha"))
        self.assertEqual(len(api.calls), 4)  # la liste des mois puis les trois mois, une seule fois
        impatient = ChessCom(fetch=api, cache_seconds=0)
        impatient.recent_games("alpha", limit=1)
        impatient.recent_games("alpha", limit=1)
        self.assertEqual(len(api.calls), 8)

    def test_player_without_games(self):
        self.assertEqual(ChessCom(fetch=FakeApi({})).recent_games("alpha"), {"player": "alpha", "games": []})

    def test_refusals(self):
        api = sample_api()
        client = ChessCom(fetch=api)
        for username in ("", "ab", "deux mots", "a/../b", "x" * 26, None, 12):
            with self.assertRaises(ChessComError) as caught:
                client.recent_games(username)
            self.assertEqual(caught.exception.status, 400)
        self.assertEqual(api.calls, [])  # rien n'est parti vers Chess.com
        with self.assertRaises(ChessComError) as caught:
            client.recent_games("inconnu")
        self.assertEqual(caught.exception.status, 404)


class _Api(BaseHTTPRequestHandler):
    """Petit serveur local qui répond comme l'API (JSON compressé, erreurs)."""

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        answers = {
            "/gzip": (200, json.dumps({"agent": self.headers.get("User-Agent")}).encode(), True),
            "/plain": (200, b'{"games": []}', False),
            "/missing": (404, b'{"code": 0, "message": "not found"}', True),
            "/busy": (429, b"{}", False),
            "/broken": (500, b"{}", False),
            "/html": (200, b"<html></html>", False),
            "/list": (200, b"[]", False),
            "/damaged": (200, b"pas du gzip", True),
        }
        status, body, compressed = answers[self.path]
        if compressed and self.path != "/damaged":
            body = gzip.compress(body)
        self.send_response(status)
        if compressed:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class FetchJsonTest(unittest.TestCase):
    def setUp(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Api)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_address[1]}"

    def status_of(self, path) -> int:
        with self.assertRaises(ChessComError) as caught:
            fetch_json(self.base + path)
        return caught.exception.status

    def test_json_answers(self):
        self.assertEqual(fetch_json(self.base + "/plain"), {"games": []})
        agent = fetch_json(self.base + "/gzip")["agent"]
        self.assertTrue(agent and "@" not in agent)

    def test_errors(self):
        self.assertEqual(self.status_of("/missing"), 404)
        self.assertEqual(self.status_of("/busy"), 503)
        for path in ("/broken", "/html", "/list", "/damaged"):
            self.assertEqual(self.status_of(path), 502, path)

    def test_unreachable_server(self):
        with socket.socket() as probe:  # un port libre, que personne n'écoute
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        with self.assertRaises(ChessComError) as caught:
            fetch_json(f"http://127.0.0.1:{port}/plain", timeout=2)
        self.assertEqual(caught.exception.status, 502)


def wait_event(events, name, predicate=lambda data: True):
    """Attend sur le flux d'un joueur le prochain événement `name` qui convient."""
    while True:
        event, data = events.get(timeout=10)
        if event == name and predicate(data):
            return data


class ServiceImportTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        analyst = Analyst(EnginePool(FAKE_ENGINE, size=2), ReviewStore(self.root / "reviews.json"))
        self.addCleanup(analyst.close)
        self.service = Service(GameStore(self.root / "games.json"), analyst, ChessCom(fetch=sample_api()))

    def join(self, token, name):
        self.service.login(token, name)
        return self.service.connect(token)[1]

    def status_of(self, action) -> int:
        with self.assertRaises(ServiceError) as caught:
            action()
        return caught.exception.status

    def test_import_a_pgn_once(self):
        alice, bob = self.join(ALICE, "Alice"), self.join(BOB, "Bob")
        imported = self.service.import_pgn(ALICE, chesscom_pgn())
        self.assertEqual(imported, {"id": "chesscom-live-123456789"})
        wait_event(alice, "archive")
        wait_event(bob, "archive")
        self.assertEqual(self.service.import_pgn(BOB, chesscom_pgn()), imported)  # déjà là : pas de doublon
        (summary,) = self.service.archive()
        self.assertEqual((summary["id"], summary["source"], summary["moveCount"]), (imported["id"], "chess.com", 7))
        self.assertEqual(self.service.archived(imported["id"])["white"], "Alpha")
        reloaded = GameStore(self.root / "games.json")
        self.assertEqual(reloaded.get(imported["id"])["reason"], "checkmate")

    def test_from_chesscom_to_the_review(self):
        alice = self.join(ALICE, "Alice")
        found = self.service.chesscom_games(ALICE, "alpha")
        self.assertEqual(len(found["games"]), 5)
        game_id = self.service.import_pgn(ALICE, found["games"][0]["pgn"])["id"]
        self.assertEqual(game_id, "chesscom-live-6")
        self.assertEqual(self.service.review(ALICE, game_id)["status"], "running")
        review = wait_event(alice, "review", lambda data: "review" in data or "error" in data)["review"]
        self.assertEqual((len(review["moves"]), review["positions"][-1]["over"]), (7, "checkmate"))

    def test_refusals(self):
        self.join(ALICE, "Alice")
        self.assertEqual(self.status_of(lambda: self.service.import_pgn(ALICE, "1. e4 Ke3")), 400)
        self.assertEqual(self.status_of(lambda: self.service.import_pgn(ALICE, None)), 400)
        self.assertEqual(self.status_of(lambda: self.service.import_pgn("z" * 16, chesscom_pgn())), 401)
        self.assertEqual(self.status_of(lambda: self.service.chesscom_games("z" * 16, "alpha")), 401)
        self.assertEqual(self.status_of(lambda: self.service.chesscom_games(ALICE, "x")), 400)
        self.assertEqual(self.status_of(lambda: self.service.chesscom_games(ALICE, "inconnu")), 404)
        self.assertEqual(self.service.archive(), [])
        self.service.chesscom = None
        self.assertEqual(self.status_of(lambda: self.service.chesscom_games(ALICE, "alpha")), 503)

    def test_no_import_during_a_match(self):
        self.join(ALICE, "Alice")
        bob = self.join(BOB, "Bob")
        self.service.challenge(ALICE, "Bob")
        self.service.answer(BOB, wait_event(bob, "lobby", lambda data: data["incoming"])["incoming"][0]["id"], True)
        self.assertEqual(self.status_of(lambda: self.service.import_pgn(ALICE, chesscom_pgn())), 409)
        self.assertEqual(self.status_of(lambda: self.service.chesscom_games(BOB, "alpha")), 409)


if __name__ == "__main__":
    unittest.main()
