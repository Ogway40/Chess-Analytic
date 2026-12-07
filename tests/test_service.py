"""Tests du déroulé d'une partie côté serveur (sans réseau)."""

import json
import tempfile
import unittest
from pathlib import Path

from server.service import Service, ServiceError
from server.storage import GameStore

ALICE, BOB, CAROL = "a" * 16, "b" * 16, "c" * 16


def drain(events) -> dict:
    """Vide un flux et renvoie le dernier message reçu pour chaque type d'événement."""
    latest = {}
    while not events.empty():
        item = events.get()
        if item is None:
            latest["closed"] = True
        else:
            latest[item[0]] = item[1]
    return latest


class ServiceTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "data" / "games.json"
        self.service = Service(GameStore(self.path), grace=30)

    def join(self, token, name):
        self.service.login(token, name)
        return self.service.connect(token)[1]

    def start_match(self):
        """Alice défie Bob, Bob accepte. Renvoie (flux, jeton) des Blancs puis des Noirs."""
        alice, bob = self.join(ALICE, "Alice"), self.join(BOB, "Bob")
        self.service.challenge(ALICE, "bob")  # la casse du pseudo est ignorée
        challenge = drain(bob)["lobby"]["incoming"][0]
        self.assertEqual(challenge["from"], "Alice")
        self.service.answer(BOB, challenge["id"], True)
        seats = {drain(alice)["game"]["you"]: (alice, ALICE), drain(bob)["game"]["you"]: (bob, BOB)}
        return seats["w"], seats["b"]

    def test_names(self):
        self.join(ALICE, "Alice")
        with self.assertRaises(ServiceError) as caught:
            self.service.login(BOB, "alice")
        self.assertEqual(caught.exception.status, 409)
        for bad in ("", "   ", "x" * 21, "<script>", None):
            with self.assertRaises(ServiceError):
                self.service.login(BOB, bad)
        self.assertEqual(self.service.login(BOB, "  Bob   le  Grand ")["name"], "Bob le Grand")

    def test_lobby_lists_other_connected_players(self):
        alice = self.join(ALICE, "Alice")
        self.join(BOB, "Bob")
        self.assertEqual(drain(alice)["lobby"]["players"], [{"name": "Bob", "playing": False}])

    def test_full_game_is_saved(self):
        (white, white_token), (black, black_token) = self.start_match()
        with self.assertRaises(ServiceError):
            self.service.move(black_token, "e7e5")  # pas son tour
        with self.assertRaises(ServiceError):
            self.service.move(white_token, "e2e5")  # coup illégal
        for token, uci in ((white_token, "f2f3"), (black_token, "e7e5"), (white_token, "g2g4")):
            self.service.move(token, uci)
        state = drain(black)["game"]
        self.assertEqual((state["status"], state["turn"], len(state["moves"])), ("playing", "b", 3))
        self.assertIn("d8h4", state["legalMoves"])

        self.service.move(black_token, "d8h4")
        final = drain(white)
        self.assertEqual((final["game"]["status"], final["game"]["result"]), ("over", "0-1"))
        self.assertEqual(final["game"]["legalMoves"], [])
        self.assertIn("archive", final)
        self.assertFalse(final["lobby"]["players"][0]["playing"])  # les joueurs sont libérés

        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["reason"], "checkmate")
        self.assertEqual([m["san"] for m in saved[0]["moves"]], ["f3", "e5", "g4", "Qh4#"])
        self.assertIn("1. f3 e5 2. g4 Qh4# 0-1", saved[0]["pgn"])

        # Les parties sont relues au redémarrage.
        reloaded = Service(GameStore(self.path))
        self.assertEqual(reloaded.archive()[0]["moveCount"], 4)
        self.assertEqual(reloaded.archived(saved[0]["id"])["white"], saved[0]["white"])

    def test_resignation(self):
        (white, white_token), (black, black_token) = self.start_match()
        self.service.move(white_token, "e2e4")
        self.service.resign(black_token)
        game = drain(white)["game"]
        self.assertEqual((game["result"], game["reason"]), ("1-0", "resignation"))

    def test_game_without_moves_is_not_saved(self):
        (_, white_token), _ = self.start_match()
        self.service.resign(white_token)
        self.assertEqual(self.service.archive(), [])

    def test_reload_keeps_the_game(self):
        (white, white_token), (black, black_token) = self.start_match()
        self.service.move(white_token, "e2e4")
        stream = self.service.lobby.players[black_token].stream
        self.service.disconnect(black_token, stream)
        self.assertFalse(drain(white)["game"]["opponentOnline"])
        resumed = drain(self.service.connect(black_token)[1])["game"]
        self.assertEqual((resumed["status"], len(resumed["moves"])), ("playing", 1))
        self.assertTrue(drain(white)["game"]["opponentOnline"])

    def test_abandonment_after_grace(self):
        (white, white_token), (black, black_token) = self.start_match()
        self.service.move(white_token, "e2e4")
        self.service.disconnect(black_token, self.service.lobby.players[black_token].stream)
        self.service.sweep()
        self.assertEqual(drain(white)["game"]["status"], "playing")  # délai pas encore écoulé
        self.service.grace = 0
        self.service.sweep()
        game = drain(white)["game"]
        self.assertEqual((game["result"], game["reason"]), ("1-0", "abandonment"))
        self.assertNotIn(black_token, self.service.lobby.players)

    def test_second_tab_replaces_the_first(self):
        first = self.join(ALICE, "Alice")
        self.service.connect(ALICE)
        closed = drain(first)
        self.assertEqual(closed["bye"], {"reason": "replaced"})
        self.assertTrue(closed["closed"])
        self.service.disconnect(ALICE, 1)  # la fermeture de l'ancien flux est ignorée
        self.assertTrue(self.service.lobby.players[ALICE].online)

    def test_challenges(self):
        alice, bob, carol = self.join(ALICE, "Alice"), self.join(BOB, "Bob"), self.join(CAROL, "Carol")
        with self.assertRaises(ServiceError):
            self.service.challenge(ALICE, "Alice")
        with self.assertRaises(ServiceError):
            self.service.challenge(ALICE, "Personne")

        # Refus, puis annulation par l'auteur.
        self.service.challenge(ALICE, "Bob")
        self.service.answer(BOB, drain(bob)["lobby"]["incoming"][0]["id"], False)
        self.assertEqual(drain(alice)["lobby"]["outgoing"], [])
        self.service.challenge(ALICE, "Bob")
        self.service.answer(ALICE, drain(alice)["lobby"]["outgoing"][0]["id"], False)
        self.assertEqual(drain(bob)["lobby"]["incoming"], [])

        # Deux défis croisés lancent la partie ; Carol ne peut plus défier Alice.
        self.service.challenge(ALICE, "Bob")
        self.service.challenge(BOB, "Alice")
        self.assertEqual(drain(alice)["game"]["status"], "playing")
        with self.assertRaises(ServiceError):
            self.service.challenge(CAROL, "Alice")
        self.assertTrue(all(player["playing"] for player in drain(carol)["lobby"]["players"]))


if __name__ == "__main__":
    unittest.main()
