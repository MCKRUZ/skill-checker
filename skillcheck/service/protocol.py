"""JSON-lines protocol between the desktop shell and the engine.

Requests arrive on stdin, one per line: {"id": 1, "method": "skills.list", "params": {...}}.
Replies go to stdout: {"id": 1, "result": ...} or {"id": 1, "error": {"message", "type"}}.
Events go to stdout too: {"event": "check.tool_done", "data": {...}}.

stdout belongs to the protocol alone. Anything else that prints (a library, a stray debug line) is sent to
stderr instead, because one foreign line on stdout would be read as a broken message.
"""
from __future__ import annotations

import json
import sys
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, TextIO

from ..shared_reads import Reads
from .page_reads import PageReads


class ApiError(Exception):
    """An expected failure that the UI should show as-is (bad input, missing item, refused action)."""


class Channel:
    """Serialised writer for protocol messages; safe to call from any thread."""

    def __init__(self, out: TextIO) -> None:
        self._out = out
        self._lock = threading.Lock()
        self.before_event: Callable[[str], None] = lambda _name: None

    def send(self, message: dict) -> None:
        line = json.dumps(message, ensure_ascii=False, default=str)
        with self._lock:
            self._out.write(line + "\n")
            self._out.flush()

    def event(self, name: str, data: dict | None = None) -> None:
        self.before_event(name)
        self.send({"event": name, "data": data or {}})


Handler = Callable[[dict], Any]


def invoke(handlers: dict[str, Handler], msg: dict) -> dict:
    """Run one request and build its reply. Every failure becomes an error reply, never an exception."""
    rid = msg.get("id")
    method = msg.get("method")
    handler = handlers.get(method) if isinstance(method, str) else None
    if handler is None:
        return {"id": rid, "error": {"message": f"Unknown method: {method}", "type": "unknown_method"}}
    params = msg.get("params") or {}
    try:
        if not isinstance(params, dict):
            raise ApiError("params must be an object")
        return {"id": rid, "result": handler(params)}
    except ApiError as e:
        return {"id": rid, "error": {"message": str(e), "type": "api"}}
    except Exception as e:  # noqa: BLE001 - report every failure to the caller instead of dying
        traceback.print_exc(file=sys.stderr)
        return {"id": rid, "error": {"message": f"{type(e).__name__}: {e}", "type": "internal"}}


class Server:
    def __init__(self, channel: Channel, handlers: dict[str, Handler], workers: int = 6,
                 pages: PageReads | None = None) -> None:
        self.channel = channel
        self.handlers = handlers
        self.pages = pages or PageReads()
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="rpc")

    def handle_line(self, line: str) -> None:
        line = line.strip()
        if not line:
            return
        try:
            msg = json.loads(line)
            if not isinstance(msg, dict):
                raise ValueError("a request must be a JSON object")
        except ValueError as e:
            self.channel.event("engine.protocol_error", {"message": str(e), "line": line[:200]})
            return
        self._pool.submit(self._dispatch, msg, self.pages.arrived(msg.get("method")))

    def _dispatch(self, msg: dict, reads: Reads | None) -> None:
        self.channel.send(self.pages.answer(msg.get("method"), reads, lambda: invoke(self.handlers, msg)))

    def serve(self, stdin: TextIO) -> None:
        for line in stdin:
            self.handle_line(line)
        self._pool.shutdown(wait=False, cancel_futures=True)
