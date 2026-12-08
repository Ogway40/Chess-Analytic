"""Analyse à la demande : plateau d'analyse en direct et bilans de partie.

L'`Analyst` possède la réserve de moteurs. Les recherches tournent dans des
fils à part et envoient leurs résultats aux joueurs par leur flux d'événements :

  analysis  {"fen", "depth", "lines", "done"}   analyse en direct d'une position
            {"fen", "error"}
  review    {"gameId", "done", "total"}         progression d'un bilan
            {"gameId", "review"}                bilan terminé
            {"gameId", "error"}

Les évaluations calculées pour un bilan sont gardées en mémoire : le plateau
d'analyse s'en sert pour noter les coups qu'on y joue (`judge`), en ne
demandant au moteur que les positions qu'il n'a pas encore vues.
"""

from __future__ import annotations

import queue
import threading
import time
from collections import OrderedDict

from ..rules import Move, Position, san, san_line
from ..storage import ReviewStore
from .engine import EngineError, EnginePool, EngineUnavailable, Line
from .positions import describe, playable_position
from .review import REVIEW_VERSION, Evaluation, build_review, win_probability

MAX_LINE = 800  # demi-coups notés au plus sur le plateau d'analyse
KNOWN_POSITIONS = 5000  # évaluations gardées en mémoire


class LiveSearch:
    """Une analyse en direct en cours, annulable depuis un autre fil."""

    def __init__(self):
        self.cancelled = threading.Event()
        self._engine = None
        self._guard = threading.Lock()

    def attach(self, engine) -> bool:
        with self._guard:
            if self.cancelled.is_set():
                return False
            self._engine = engine
            return True

    def detach(self) -> None:
        with self._guard:
            self._engine = None

    def cancel(self) -> None:
        # Le verrou garantit qu'on n'arrête jamais un moteur déjà rendu à la réserve.
        with self._guard:
            self.cancelled.set()
            if self._engine is not None:
                self._engine.stop()


class ReviewJob:
    def __init__(self, game: dict):
        self.game = game
        self.total = len(game["moves"]) + 1  # une évaluation par position
        self.done = 0
        self.subscribers = set()  # joueurs à prévenir


class Analyst:
    def __init__(
        self,
        pool: EnginePool,
        reviews: ReviewStore,
        *,
        review_depth: int = 16,
        review_time_ms: int = 2000,
        review_workers: int = 4,
        live_depth: int = 24,
        live_time_ms: int = 20000,
        live_interval: float = 0.15,
    ):
        self.pool = pool
        self.reviews = reviews
        self.review_depth = review_depth
        self.review_time_ms = review_time_ms
        self.review_workers = max(1, min(review_workers, pool.size))
        self.judge_workers = max(1, min(review_workers, pool.size - 1))  # un moteur reste à l'analyse en direct
        self.live_depth = live_depth
        self.live_time_ms = live_time_ms
        self.live_interval = live_interval
        self._lock = threading.Lock()
        self._live: dict[object, LiveSearch] = {}  # joueur -> recherche en cours
        self._jobs: dict[str, ReviewJob] = {}  # identifiant de partie -> bilan en cours
        self._judging: dict[object, threading.Event] = {}  # joueur -> annulation de sa notation en cours
        self._known: OrderedDict[str, Evaluation] = OrderedDict()  # position (Position.key) -> évaluation

    def status(self) -> dict:
        return {"available": self.pool.available, "engine": self.pool.name}

    def close(self) -> None:
        """Arrête les analyses en direct et les moteurs."""
        with self._lock:
            searches, self._live = list(self._live.values()), {}
            judging, self._judging = list(self._judging.values()), {}
        for search in searches:
            search.cancel()
        for cancelled in judging:
            cancelled.set()
        self.pool.close()

    def release(self, player) -> None:
        """Le joueur quitte l'analyse (déconnexion, partie qui commence) : tout s'arrête pour lui."""
        self.stop_live(player)
        with self._lock:
            cancelled = self._judging.pop(player, None)
        if cancelled is not None:
            cancelled.set()

    # --- Plateau d'analyse --------------------------------------------------------

    def position(self, fen) -> dict:
        """Coups légaux et état d'une position (lève ValueError si elle est injouable)."""
        return describe(playable_position(fen))

    def play(self, fen, uci) -> dict:
        """Joue un coup sur une position libre ; renvoie le coup et la position obtenue."""
        position = playable_position(fen)
        legal = position.legal_moves()
        move = _legal_move(uci, legal)
        following = position.apply(move)
        view = describe(following)
        return {
            "move": {"uci": move.uci(), "san": san(position, move, legal), "fen": view["fen"], "check": view["check"]},
            "position": view,
        }

    def judge(self, player, fen, ucis) -> dict:
        """Apprécie les coups d'une ligne jouée sur le plateau, avec les règles d'un bilan.

        Renvoie {"moves": [{"class", "best", "opening"}], "opening"}, `best` étant le
        coup que le moteur préférait dans la position ({"uci", "san"}) et `opening` le
        nom de la variante pour un coup théorique (None sinon). Les évaluations déjà
        connues sont reprises : un coup de plus ne coûte qu'une position à analyser.
        Une nouvelle demande du même joueur remplace la précédente, qui renvoie
        alors {"replaced": True}.
        """
        positions = [playable_position(fen)]
        if not isinstance(ucis, list) or len(ucis) > MAX_LINE:
            raise ValueError("Ligne de coups invalide.")
        moves = []
        for uci in ucis:
            move = _legal_move(uci, positions[-1].legal_moves())
            moves.append({"uci": move.uci()})
            positions.append(positions[-1].apply(move))
        if not self.pool.available:
            raise EngineUnavailable()

        cancelled = threading.Event()
        with self._lock:
            previous = self._judging.pop(player, None)
            self._judging[player] = cancelled
        if previous is not None:
            previous.set()
        try:
            evaluations = self._evaluate_all(positions, self.judge_workers, cancelled=cancelled)
        finally:
            with self._lock:
                if self._judging.get(player) is cancelled:
                    del self._judging[player]
        if evaluations is None:
            return {"replaced": True}

        line = {"id": None, "startFen": positions[0].fen(), "moves": moves}
        review = build_review(line, evaluations, depth=self.review_depth, engine=self.pool.name or "moteur UCI")
        return {
            "opening": review["opening"],
            "moves": [
                {"class": verdict["class"], "best": before["best"], "opening": verdict.get("opening")}
                for verdict, before in zip(review["moves"], review["positions"])
            ],
        }

    def start_live(self, player, fen, lines: int = 3) -> None:
        """Lance l'analyse en direct d'une position pour ce joueur (remplace la précédente)."""
        position = playable_position(fen)
        if not self.pool.available:
            raise EngineUnavailable()
        lines = max(1, min(lines if isinstance(lines, int) else 3, 5))
        search = LiveSearch()
        with self._lock:
            previous = self._live.pop(player, None)
            self._live[player] = search
        if previous is not None:
            previous.cancel()
        threading.Thread(target=self._run_live, args=(player, search, position, lines), daemon=True).start()

    def stop_live(self, player) -> None:
        with self._lock:
            search = self._live.pop(player, None)
        if search is not None:
            search.cancel()

    def _run_live(self, player, search: LiveSearch, position: Position, multipv: int) -> None:
        fen = position.fen()
        try:
            if not position.legal_moves():
                return  # partie finie : rien à chercher, le navigateur le sait déjà
            last_sent = 0.0

            def progress(found: list[Line]) -> None:
                nonlocal last_sent
                now = time.monotonic()
                if now - last_sent >= self.live_interval and not search.cancelled.is_set():
                    last_sent = now
                    player.send("analysis", _live_view(position, found, done=False))

            with self.pool.borrow() as engine:
                if not search.attach(engine):
                    return
                try:
                    found = engine.search(
                        fen,
                        depth=self.live_depth,
                        movetime=self.live_time_ms,
                        multipv=multipv,
                        on_update=progress,
                        cancelled=search.cancelled,
                    )
                finally:
                    search.detach()
            if found and not search.cancelled.is_set():
                player.send("analysis", _live_view(position, found, done=True))
        except EngineError as error:
            if not search.cancelled.is_set():
                player.send("analysis", {"fen": fen, "error": str(error)})
        finally:
            with self._lock:
                if self._live.get(player) is search:
                    del self._live[player]

    # --- Bilan de partie ----------------------------------------------------------

    def review(self, player, game: dict, start: bool = True) -> dict:
        """Renvoie le bilan d'une partie s'il existe, sinon le lance (si `start`)."""
        saved = self.reviews.get(game["id"])
        if saved is not None and saved.get("version") == REVIEW_VERSION:
            return {"status": "done", "review": saved}
        with self._lock:
            job = self._jobs.get(game["id"])
            if job is None:
                if not start:
                    return {"status": "none"}
                if not self.pool.available:
                    raise EngineUnavailable()
                job = self._jobs[game["id"]] = ReviewJob(game)
                threading.Thread(target=self._run_review, args=(job,), daemon=True).start()
            job.subscribers.add(player)
            return {"status": "running", "done": job.done, "total": job.total}

    def _run_review(self, job: ReviewJob) -> None:
        game = job.game
        try:
            positions = [Position.from_fen(game["startFen"])]
            for record in game["moves"]:
                positions.append(positions[-1].apply(Move.from_uci(record["uci"])))
            evaluations = self._evaluate_all(positions, self.review_workers, on_progress=lambda: self._report_progress(job))
            review = build_review(game, evaluations, depth=self.review_depth, engine=self.pool.name or "moteur UCI")
            self.reviews.put(game["id"], review)
            self._finish(job, {"gameId": game["id"], "review": review})
        except EngineError as error:
            self._finish(job, {"gameId": game["id"], "error": str(error)})
        except Exception as error:
            self._finish(job, {"gameId": game["id"], "error": "Le bilan a échoué."})
            print(f"[analyse] bilan de la partie {game['id']} : {error!r}")

    def _evaluate_all(self, positions: list[Position], workers: int, *, on_progress=None, cancelled=None):
        """Une évaluation par position, à plusieurs moteurs ; None si `cancelled` est levé en route.

        Les positions finies ou déjà vues ne passent pas par le moteur.
        """
        evaluations = [self._known_evaluation(position) for position in positions]
        todo: queue.SimpleQueue[int] = queue.SimpleQueue()
        missing = 0
        for index, evaluation in enumerate(evaluations):
            if evaluation is None:
                todo.put(index)
                missing += 1
            elif on_progress:
                on_progress()
        failures: list[Exception] = []

        def worker() -> None:
            # Chaque fil garde le même moteur pour toutes ses positions.
            try:
                with self.pool.borrow() as engine:
                    while not failures and not (cancelled is not None and cancelled.is_set()):
                        try:
                            index = todo.get_nowait()
                        except queue.Empty:
                            return
                        evaluations[index] = self._search(engine, positions[index], cancelled)
                        if on_progress:
                            on_progress()
            except Exception as error:  # remonté au fil qui attend le résultat
                failures.append(error)

        threads = [threading.Thread(target=worker, daemon=True) for _ in range(min(workers, missing))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        if cancelled is not None and cancelled.is_set():
            return None
        if failures:
            raise failures[0]
        return evaluations

    def _known_evaluation(self, position: Position) -> Evaluation | None:
        if not position.legal_moves():
            return Evaluation.finished(position)
        with self._lock:
            known = self._known.get(position.key())
            if known is not None:
                self._known.move_to_end(position.key())
            return known

    def _search(self, engine, position: Position, cancelled=None) -> Evaluation:
        found = engine.search(
            position.fen(), depth=self.review_depth, movetime=self.review_time_ms, multipv=2, cancelled=cancelled
        )
        if not found:
            raise EngineError("Le moteur n'a rien renvoyé.")
        evaluation = Evaluation.from_lines(found)
        if cancelled is None or not cancelled.is_set():  # une recherche interrompue ne se garde pas
            with self._lock:
                self._known[position.key()] = evaluation
                while len(self._known) > KNOWN_POSITIONS:
                    self._known.popitem(last=False)
        return evaluation

    def _report_progress(self, job: ReviewJob) -> None:
        with self._lock:
            job.done += 1
            message = {"gameId": job.game["id"], "done": job.done, "total": job.total}
            subscribers = list(job.subscribers)
        for player in subscribers:
            player.send("review", message)

    def _finish(self, job: ReviewJob, message: dict) -> None:
        with self._lock:
            self._jobs.pop(job.game["id"], None)
            subscribers = list(job.subscribers)
        for player in subscribers:
            player.send("review", message)


def _legal_move(uci, legal: list[Move]) -> Move:
    """Le coup légal désigné par `uci` (lève ValueError sinon)."""
    try:
        move = Move.from_uci(uci) if isinstance(uci, str) else None
    except ValueError:
        move = None
    if move not in legal:
        raise ValueError("Coup illégal.")
    return move


def _live_view(position: Position, found: list[Line], done: bool) -> dict:
    return {
        "fen": position.fen(),
        "depth": found[0].depth,
        "done": done,
        "lines": [
            {
                "cp": line.cp,
                "mate": line.mate,
                "win": round(win_probability(line.cp, line.mate), 4),
                "uci": list(line.pv[:12]),
                "san": san_line(position, list(line.pv), 12),
            }
            for line in found
        ],
    }
