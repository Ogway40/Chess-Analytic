"""Dialogue avec un moteur d'échecs UCI (Stockfish) lancé en sous-processus.

Ce module ne connaît que le protocole UCI : on lui donne une position (FEN),
il renvoie les variantes proposées par le moteur. Pour changer de moteur, il
suffit de pointer `STOCKFISH` vers un autre exécutable UCI.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
from contextlib import contextmanager
from dataclasses import dataclass

_USUAL_PATHS = ("/usr/games/stockfish", "/usr/local/bin/stockfish", "/usr/bin/stockfish", "/opt/homebrew/bin/stockfish")
_GRACE_SECONDS = 15  # marge laissée au moteur au-delà du temps demandé


class EngineError(Exception):
    """Le moteur a planté ou répond n'importe quoi."""


class EngineUnavailable(EngineError):
    """Aucun moteur n'est installé sur le serveur."""

    def __init__(self):
        super().__init__("Stockfish n'est pas installé sur le serveur. Installez-le avec : sudo apt install stockfish")


@dataclass(frozen=True)
class Line:
    """Une variante du moteur. Le score est donné du point de vue des Blancs."""

    depth: int
    cp: int | None  # avantage en centièmes de pion
    mate: int | None  # mat en N coups : positif pour les Blancs, négatif pour les Noirs
    pv: tuple[str, ...]  # suite de coups en UCI


def find_engine(configured: str | None = None) -> str | None:
    """Chemin de l'exécutable du moteur, ou None s'il est introuvable."""
    if configured:
        return shutil.which(configured) or (configured if os.path.isfile(configured) else None)
    return shutil.which("stockfish") or next((path for path in _USUAL_PATHS if os.path.isfile(path)), None)


def parse_info(raw: str, sign: int) -> tuple[int, Line] | None:
    """Lit une ligne « info … » ; renvoie (rang de la variante, variante) ou None."""
    tokens = raw.split()
    if not tokens or tokens[0] != "info" or "score" not in tokens or "pv" not in tokens:
        return None
    if "lowerbound" in tokens or "upperbound" in tokens:
        return None  # borne provisoire : le score exact suit
    try:
        score = tokens.index("score")
        kind, value = tokens[score + 1], sign * int(tokens[score + 2])
        depth = int(tokens[tokens.index("depth") + 1])
        rank = int(tokens[tokens.index("multipv") + 1]) if "multipv" in tokens else 1
    except (ValueError, IndexError):
        return None
    if kind not in ("cp", "mate"):
        return None
    pv = tuple(tokens[tokens.index("pv") + 1 :])
    return rank, Line(depth, value if kind == "cp" else None, value if kind == "mate" else None, pv)


class UciEngine:
    """Un processus moteur. Une seule recherche à la fois."""

    def __init__(self, command: str | list[str], threads: int = 1, hash_mb: int = 64):
        """`command` est le chemin de l'exécutable, ou une commande complète (liste)."""
        try:
            self._process = subprocess.Popen(
                [command] if isinstance(command, str) else list(command),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
        except OSError as error:
            raise EngineError(f"Impossible de lancer le moteur : {error}") from None
        self._write_lock = threading.Lock()
        self.name = "moteur UCI"
        with self._watchdog(_GRACE_SECONDS):
            self._send("uci")
            for line in self._read_until("uciok"):
                if line.startswith("id name "):
                    self.name = line.removeprefix("id name ")
            self._send(f"setoption name Threads value {threads}")
            self._send(f"setoption name Hash value {hash_mb}")
            self._send("isready")
            self._read_until("readyok")

    def search(
        self,
        fen: str,
        *,
        depth: int | None = None,
        movetime: int | None = None,
        multipv: int = 1,
        on_update=None,
        cancelled: threading.Event | None = None,
    ) -> list[Line]:
        """Analyse une position et renvoie les variantes, la meilleure en premier.

        `on_update(variantes)` est appelé à chaque progrès. Si `cancelled` est
        levé, la recherche s'arrête et renvoie ce qu'elle a trouvé jusque-là.
        """
        sign = 1 if fen.split()[1] == "w" else -1
        limits = (f" depth {depth}" if depth else "") + (f" movetime {movetime}" if movetime else "")
        found: dict[int, Line] = {}
        stop_sent = False
        with self._watchdog((movetime or 60_000) / 1000 + _GRACE_SECONDS):
            self._send(f"setoption name MultiPV value {multipv}")
            self._send(f"position fen {fen}")
            self._send("go" + (limits or " depth 12"))
            while True:
                raw = self._read()
                if raw.startswith("bestmove"):
                    break
                if cancelled is not None and cancelled.is_set() and not stop_sent:
                    self._send("stop")
                    stop_sent = True
                parsed = parse_info(raw, sign)
                if parsed is None:
                    continue
                rank, line = parsed
                found[rank] = line
                # Le moteur écrit ses variantes par lots (rang 1, 2, 3…) : on attend la
                # fin du lot, sinon un même coup pourrait apparaître à deux rangs.
                if on_update is not None and not stop_sent and rank == max(found):
                    on_update([found[key] for key in sorted(found)])
        return [found[key] for key in sorted(found)]

    def stop(self) -> None:
        """Interrompt la recherche en cours (appelable depuis un autre fil)."""
        try:
            self._send("stop")
        except EngineError:
            pass

    def close(self) -> None:
        try:
            self._send("quit")
        except EngineError:
            pass
        try:
            self._process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
        for pipe in (self._process.stdin, self._process.stdout):
            try:
                pipe.close()
            except OSError:
                pass

    # --- Tuyauterie -------------------------------------------------------------

    def _send(self, command: str) -> None:
        if "\n" in command or "\r" in command:
            raise EngineError("commande invalide")
        try:
            with self._write_lock:
                self._process.stdin.write(command + "\n")
                self._process.stdin.flush()
        except (OSError, ValueError):
            raise EngineError("Le moteur ne répond plus.") from None

    def _read(self) -> str:
        line = self._process.stdout.readline()
        if not line:
            raise EngineError("Le moteur s'est arrêté.")
        return line.strip()

    def _read_until(self, expected: str) -> list[str]:
        lines = []
        while True:
            line = self._read()
            lines.append(line)
            if line == expected:
                return lines

    @contextmanager
    def _watchdog(self, seconds: float):
        """Tue le moteur s'il reste muet trop longtemps, pour ne jamais bloquer le serveur."""
        timer = threading.Timer(seconds, self._process.kill)
        timer.daemon = True
        timer.start()
        try:
            yield
        finally:
            timer.cancel()


class EnginePool:
    """Réserve de moteurs : limite le nombre de recherches simultanées."""

    def __init__(self, path: str | list[str] | None, size: int, keep_idle: int = 2):
        self.path = path  # exécutable du moteur ; None s'il n'est pas installé
        self.size = size
        self.name: str | None = None  # connu après le premier lancement
        self._keep_idle = keep_idle
        self._slots = threading.BoundedSemaphore(size)
        self._idle: list[UciEngine] = []
        self._closed = False
        self._lock = threading.Lock()

    @property
    def available(self) -> bool:
        return self.path is not None

    def close(self) -> None:
        """Arrête les moteurs au repos ; ceux qui sont prêtés s'arrêteront à leur retour."""
        with self._lock:
            self._closed = True
            idle, self._idle = self._idle, []
        for engine in idle:
            engine.close()

    @contextmanager
    def borrow(self):
        """Prête un moteur le temps d'un bloc `with` (attend s'ils sont tous pris)."""
        if self.path is None:
            raise EngineUnavailable()
        with self._slots:
            with self._lock:
                engine = self._idle.pop() if self._idle else None
            if engine is None:
                engine = UciEngine(self.path)
                self.name = engine.name
            try:
                yield engine
            except BaseException:
                engine.close()  # état inconnu : on ne le réutilise pas
                raise
            with self._lock:
                if not self._closed and len(self._idle) < self._keep_idle:
                    self._idle.append(engine)
                    engine = None
            if engine is not None:
                engine.close()
