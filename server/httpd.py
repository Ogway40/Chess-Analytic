"""Serveur HTTP : fichiers du site, API JSON et flux d'événements.

Le navigateur envoie ses actions par des requêtes POST et reçoit les mises à
jour par un flux « Server-Sent Events » (GET /api/events). Tout repose sur la
bibliothèque standard de Python.
"""

from __future__ import annotations

import json
import queue
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from . import config
from .analysis import Analyst, EnginePool, find_engine
from .chesscom import ChessCom
from .config import GAMES_FILE, HOST, MAX_BODY, PING_INTERVAL, PORT, WEB_DIR
from .service import Service, ServiceError
from .storage import GameStore, ReviewStore

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}

# Actions du navigateur : chemin -> appel du service (jeton de session, corps JSON).
ROUTES = {
    "/api/login": lambda service, token, body: service.login(token, body.get("name")),
    "/api/logout": lambda service, token, body: service.logout(token),
    "/api/challenge": lambda service, token, body: service.challenge(token, body.get("to")),
    "/api/challenge/accept": lambda service, token, body: service.answer(token, body.get("id"), True),
    "/api/challenge/decline": lambda service, token, body: service.answer(token, body.get("id"), False),
    "/api/move": lambda service, token, body: service.move(token, body.get("uci")),
    "/api/resign": lambda service, token, body: service.resign(token),
    "/api/analysis/position": lambda service, token, body: service.analysis_position(token, body.get("fen")),
    "/api/analysis/move": lambda service, token, body: service.analysis_move(token, body.get("fen"), body.get("uci")),
    "/api/analysis/live": lambda service, token, body: service.analysis_live(token, body.get("fen"), body.get("lines")),
    "/api/analysis/judge": lambda service, token, body: service.analysis_judge(token, body.get("fen"), body.get("moves")),
    "/api/analysis/stop": lambda service, token, body: service.analysis_stop(token),
    "/api/review": lambda service, token, body: service.review(token, body.get("id"), body.get("start") is not False),
    "/api/import/chesscom": lambda service, token, body: service.chesscom_games(token, body.get("username")),
    "/api/import/pgn": lambda service, token, body: service.import_pgn(token, body.get("pgn")),
}


class Handler(BaseHTTPRequestHandler):
    server_version = "ChessAnalytic"

    @property
    def service(self) -> Service:
        return self.server.service

    def log_message(self, format, *args):  # pas de journal par requête
        pass

    # --- Routage ----------------------------------------------------------------

    def do_GET(self):
        url = urlsplit(self.path)
        path = unquote(url.path)
        if path == "/api/events":
            self._stream(parse_qs(url.query).get("token", [""])[0])
        elif path == "/api/games":
            self._call(self.service.archive)
        elif path == "/api/analysis/status":
            self._call(self.service.analysis_status)
        elif path.startswith("/api/games/"):
            self._call(lambda: self.service.archived(path.removeprefix("/api/games/")))
        elif path.startswith("/api/"):
            self._send_json(404, {"error": "Route inconnue."})
        else:
            self._send_file(path)

    def do_POST(self):
        action = ROUTES.get(urlsplit(self.path).path)
        if action is None:
            return self._send_json(404, {"error": "Route inconnue."})
        try:
            body = self._read_json()
        except ValueError:
            return self._send_json(400, {"error": "Requête invalide."})
        token = self.headers.get("X-Session", "")
        self._call(lambda: action(self.service, token, body))

    # --- Réponses ---------------------------------------------------------------

    def _call(self, action) -> None:
        try:
            result = action()
        except ServiceError as error:
            return self._send_json(error.status, {"error": str(error)})
        self._send_json(200, {"ok": True} if result is None else result)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 <= length <= MAX_BODY:
            raise ValueError("corps trop volumineux")
        body = json.loads(self.rfile.read(length)) if length else {}
        if not isinstance(body, dict):
            raise ValueError("un objet JSON est attendu")
        return body

    def _send_json(self, status: int, data) -> None:
        self._send_bytes(status, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False).encode())

    def _send_bytes(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: str) -> None:
        target = (WEB_DIR / (path.lstrip("/") or "index.html")).resolve()
        if WEB_DIR not in target.parents or not target.is_file():  # reste dans web/
            return self._send_bytes(404, "text/plain; charset=utf-8", "Page introuvable.".encode())
        content_type = CONTENT_TYPES.get(target.suffix, "application/octet-stream")
        self._send_bytes(200, content_type, target.read_bytes())

    def _stream(self, token: str) -> None:
        """Flux d'événements d'un joueur ; reste ouvert tant qu'il est connecté."""
        try:
            stream, events = self.service.connect(token)
        except ServiceError as error:
            return self._send_json(error.status, {"error": str(error)})
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            while True:
                try:
                    item = events.get(timeout=PING_INTERVAL)
                except queue.Empty:
                    # Signal de vie : permet aussi de détecter un navigateur parti.
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                if item is None:
                    break
                event, data = item
                payload = json.dumps(data, ensure_ascii=False)
                self.wfile.write(f"event: {event}\ndata: {payload}\n\n".encode())
                self.wfile.flush()
        except OSError:
            pass  # connexion coupée par le navigateur
        finally:
            self.service.disconnect(token, stream)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, service: Service):
        super().__init__(address, Handler)
        self.service = service

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):  # coupures : sans intérêt
            super().handle_error(request, client_address)


def build_analyst() -> Analyst:
    pool = EnginePool(find_engine(config.ENGINE_PATH), config.ENGINE_POOL)
    return Analyst(
        pool,
        ReviewStore(config.REVIEWS_FILE),
        review_depth=config.REVIEW_DEPTH,
        review_time_ms=config.REVIEW_TIME_MS,
        review_workers=config.REVIEW_WORKERS,
        live_depth=config.LIVE_DEPTH,
        live_time_ms=config.LIVE_TIME_MS,
    )


def serve(host: str = HOST, port: int = PORT) -> None:
    analyst = build_analyst()
    service = Service(GameStore(GAMES_FILE), analyst, ChessCom())
    service.start_sweeper()
    try:
        server = Server((host, port), service)
    except OSError as error:
        sys.exit(f"Impossible d'ouvrir le port {port} ({error.strerror}). Essayez : python3 run.py {port + 1}")
    print(f"Chess-Analytic est lancé : http://localhost:{port}")
    if analyst.pool.available:
        print(f"Analyse : moteur trouvé ({analyst.pool.path}).")
    else:
        print("Analyse désactivée : Stockfish est introuvable (sudo apt install stockfish).")
    print("Ctrl+C pour arrêter.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nArrêt du serveur.")
    finally:
        server.server_close()
        analyst.close()
