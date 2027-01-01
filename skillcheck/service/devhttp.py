"""Developer bridge: the same engine API over HTTP, so the UI can run in an ordinary browser during development
and in end-to-end tests. The desktop app never uses this; it talks over stdin/stdout.

    POST /rpc     {"method", "params"}  -> {"result"} | {"error"}
    GET  /events  server-sent events, one protocol event per message

Listens on 127.0.0.1 only, and every request must carry the token (header X-Skillcheck-Token or ?token=),
so other local pages and processes can't drive it.
"""
from __future__ import annotations

import gzip
import json
import os
import queue
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .api import Service
from .protocol import Channel, invoke

ALLOWED_ORIGINS = {"http://localhost:4200", "http://127.0.0.1:4200"}


def accepts_gzip(header: str) -> bool:
    """Whether an Accept-Encoding header allows gzip (a "gzip;q=0" entry refuses it)."""
    for part in header.split(","):
        name, _, params = part.strip().partition(";")
        if name.strip().lower() == "gzip":
            q = params.strip().lower().replace(" ", "")
            if not q.startswith("q="):
                return True
            try:
                return float(q[2:]) > 0
            except ValueError:
                return False
    return False


class BroadcastChannel(Channel):
    """Fans every event out to the connected /events streams (replies go back on the HTTP response instead)."""

    def __init__(self) -> None:
        self._subs: set[queue.Queue] = set()
        self._lock = threading.Lock()

    def send(self, message: dict) -> None:
        with self._lock:
            for q in self._subs:
                q.put(message)

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue()
        with self._lock:
            self._subs.add(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            self._subs.discard(q)


def make_handler(service: Service, channel: BroadcastChannel, token: str):
    handlers = service.handlers()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):  # noqa: A002 - quiet: stderr is for real problems
            del format, args

        def _cors(self) -> None:
            origin = self.headers.get("Origin", "")
            if origin in ALLOWED_ORIGINS:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")

        def _authorized(self) -> bool:
            q = parse_qs(urlparse(self.path).query)
            given = self.headers.get("X-Skillcheck-Token") or (q.get("token") or [""])[0]
            return secrets.compare_digest(given.encode("utf-8", "replace"), token.encode("utf-8"))

        def _json(self, code: int, body: dict) -> None:
            data = json.dumps(body, default=str).encode("utf-8")
            # Compressed when the client allows it: Avast's Web Shield resets local replies past about 255 KB,
            # and the biggest (the skills inventory, 311 KB) is 49 KB compressed.
            packed = accepts_gzip(self.headers.get("Accept-Encoding", ""))
            if packed:
                data = gzip.compress(data, 6)
            self.send_response(code)
            self._cors()
            self.send_header("Content-Type", "application/json")
            if packed:
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_OPTIONS(self) -> None:  # noqa: N802 - CORS preflight
            self.send_response(204)
            self._cors()
            self.send_header("Access-Control-Allow-Methods", "POST, GET")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Skillcheck-Token")
            self.end_headers()

        def do_POST(self) -> None:  # noqa: N802
            if urlparse(self.path).path != "/rpc" or not self._authorized():
                self._json(403, {"error": {"message": "forbidden", "type": "auth"}})
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if not 0 <= length <= 1_000_000:
                self._json(400, {"error": {"message": "bad Content-Length", "type": "protocol"}})
                return
            try:
                msg = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                self._json(400, {"error": {"message": "invalid JSON", "type": "protocol"}})
                return
            msg = msg if isinstance(msg, dict) else {}
            method = msg.get("method")
            self._json(200, service.pages.answer(method, service.pages.arrived(method), lambda: invoke(handlers, msg)))

        def do_GET(self) -> None:  # noqa: N802
            if urlparse(self.path).path != "/events" or not self._authorized():
                self._json(403, {"error": {"message": "forbidden", "type": "auth"}})
                return
            self.send_response(200)
            self._cors()
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            q = channel.subscribe()
            try:
                self.wfile.write(b": connected\n\n")
                self.wfile.flush()
                while True:
                    try:
                        msg = q.get(timeout=15)
                        chunk = f"data: {json.dumps(msg, default=str)}\n\n"
                    except queue.Empty:
                        chunk = ": keep-alive\n\n"
                    self.wfile.write(chunk.encode("utf-8"))
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
            finally:
                channel.unsubscribe(q)

    return Handler


def main(port: int) -> int:
    token = os.environ.get("SKILLCHECK_DEV_TOKEN") or secrets.token_urlsafe(16)
    channel = BroadcastChannel()
    service = Service(channel)
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(service, channel, token))
    server.daemon_threads = True
    print(f"skillcheck dev bridge on http://127.0.0.1:{port}  token={token}  home={service.home}",
          file=sys.stderr, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
