"""Salon : les joueurs présents et les défis qu'ils se lancent.

Simple état en mémoire, sans verrou ni réseau : c'est `service.py` qui
l'orchestre.
"""

from __future__ import annotations

import queue
import uuid
from dataclasses import dataclass, field


@dataclass(eq=False)
class Player:
    token: str  # identifiant de session, choisi par le navigateur
    name: str
    events: queue.Queue | None = None  # flux d'événements ouvert, sinon None
    stream: int = 0  # numéro du flux courant, pour ignorer les anciens
    offline_since: float | None = None
    match_id: str | None = None

    @property
    def online(self) -> bool:
        return self.events is not None

    def send(self, event: str, data) -> None:
        if self.events is not None:
            self.events.put((event, data))


@dataclass(eq=False)
class Challenge:
    sender: Player
    target: Player
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])


class Lobby:
    def __init__(self):
        self.players: dict[str, Player] = {}  # par jeton de session
        self.challenges: dict[str, Challenge] = {}

    # --- Joueurs ----------------------------------------------------------------

    def by_name(self, name: str) -> Player | None:
        wanted = name.casefold()
        return next((p for p in self.players.values() if p.name.casefold() == wanted), None)

    def add(self, token: str, name: str) -> Player:
        player = self.players[token] = Player(token, name)
        return player

    def rekey(self, player: Player, token: str) -> None:
        """Rattache un joueur à une nouvelle session (reprise après déconnexion)."""
        del self.players[player.token]
        player.token = token
        self.players[token] = player

    def remove(self, player: Player) -> None:
        self.drop_challenges(player)
        self.players.pop(player.token, None)

    # --- Défis ------------------------------------------------------------------

    def find_challenge(self, sender: Player, target: Player) -> Challenge | None:
        return next(
            (c for c in self.challenges.values() if c.sender is sender and c.target is target),
            None,
        )

    def add_challenge(self, sender: Player, target: Player) -> Challenge:
        challenge = Challenge(sender, target)
        self.challenges[challenge.id] = challenge
        return challenge

    def drop_challenges(self, player: Player) -> None:
        """Retire tous les défis envoyés ou reçus par ce joueur."""
        self.challenges = {
            key: c
            for key, c in self.challenges.items()
            if c.sender is not player and c.target is not player
        }

    # --- Vue envoyée au navigateur ----------------------------------------------

    def view_for(self, player: Player) -> dict:
        challenges = self.challenges.values()
        return {
            "players": sorted(
                (
                    {"name": other.name, "playing": other.match_id is not None}
                    for other in self.players.values()
                    if other.online and other is not player
                ),
                key=lambda entry: entry["name"].casefold(),
            ),
            "incoming": [{"id": c.id, "from": c.sender.name} for c in challenges if c.target is player],
            "outgoing": [{"id": c.id, "to": c.target.name} for c in challenges if c.sender is player],
        }
