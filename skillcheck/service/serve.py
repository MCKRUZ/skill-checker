"""`skillcheck serve`: the engine process the desktop app talks to over stdin/stdout."""
from __future__ import annotations

import io
import sys
import threading

from ..runner import stop_all_children
from ..sandbox import box
from .api import Service
from .protocol import Channel, Server


def main() -> int:
    # stdout carries only protocol messages; anything else printed in this process goes to stderr.
    raw_out = sys.stdout.buffer if hasattr(sys.stdout, "buffer") else None
    out = io.TextIOWrapper(raw_out, encoding="utf-8", newline="\n", line_buffering=True) if raw_out else sys.stdout
    sys.stdout = sys.stderr
    stdin = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace") if hasattr(sys.stdin, "buffer") \
        else sys.stdin
    channel = Channel(out)
    service = Service(channel)
    server = Server(channel, service.handlers(), pages=service.pages)
    channel.event("engine.ready", service.app_info({}))
    threading.Thread(target=box.sweep, name="box-sweep", daemon=True).start()   # what a crash left in Docker
    server.serve(stdin)            # returns when the app closes our stdin
    for job in service.jobs.list():
        if job["status"] == "running":
            service.jobs.cancel(job["id"])
    stop_all_children()            # scanners started with run() don't watch for a cancel
    service.jobs.wait_all(timeout=3)
    service.store.close()
    return 0
