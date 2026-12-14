"""Test helper: drives a real `skillcheck serve` process over its stdin/stdout protocol."""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from skillcheck.runner import remove_tree

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
FAST_TOOLS = ["builtin-hygiene", "builtin-structure"]


class EngineClient:
    def __init__(self, home: Path | None = None, env: dict | None = None) -> None:
        self._own_home = home is None              # a home made here is removed again by close()
        self.home = home or Path(tempfile.mkdtemp(prefix="skillcheck-home-"))
        full_env = {**os.environ, "SKILLCHECK_HOME": str(self.home), "PYTHONUTF8": "1", "SKILLCHECK_OFFLINE": "1",
                    **(env or {})}
        self.proc = subprocess.Popen([sys.executable, "-m", "skillcheck", "serve"], cwd=ROOT, env=full_env,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     creationflags=NO_WINDOW)
        self.lines: list[str] = []
        self.replies: dict[int, dict] = {}
        self.events: "queue.Queue[dict]" = queue.Queue()
        self.all_events: list[dict] = []
        self._next = 1
        self._cond = threading.Condition()
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._drain_stderr, daemon=True).start()
        self.ready = self.wait_event("engine.ready")

    def _read(self) -> None:
        assert self.proc.stdout
        for raw in self.proc.stdout:
            line = raw.decode("utf-8")
            self.lines.append(line)
            msg = json.loads(line)          # every stdout line must be a protocol message
            with self._cond:
                if "id" in msg:
                    self.replies[msg["id"]] = msg
                else:
                    self.all_events.append(msg)
                    self.events.put(msg)
                self._cond.notify_all()

    def _drain_stderr(self) -> None:
        assert self.proc.stderr
        self.stderr = []
        for raw in self.proc.stderr:
            self.stderr.append(raw.decode("utf-8", "replace"))

    def request(self, method: str, params: dict | None = None, timeout: float = 30) -> dict:
        rid = self._next
        self._next += 1
        assert self.proc.stdin
        self.proc.stdin.write((json.dumps({"id": rid, "method": method, "params": params or {}}) + "\n").encode())
        self.proc.stdin.flush()
        deadline = time.time() + timeout
        with self._cond:
            while rid not in self.replies:
                left = deadline - time.time()
                if left <= 0:
                    raise TimeoutError(f"no reply to {method}")
                self._cond.wait(left)
            return self.replies.pop(rid)

    def call(self, method: str, params: dict | None = None, timeout: float = 30):
        reply = self.request(method, params, timeout)
        if "error" in reply:
            raise AssertionError(f"{method} failed: {reply['error']}")
        return reply["result"]

    def wait_event(self, name: str, timeout: float = 120, **match) -> dict:
        deadline = time.time() + timeout
        while True:
            left = deadline - time.time()
            if left <= 0:
                raise TimeoutError(f"no {name} event")
            ev = self.events.get(timeout=left)
            if ev["event"] == name and all(ev["data"].get(k) == v for k, v in match.items()):
                return ev["data"]

    def run_job(self, method: str, params: dict, timeout: float = 300) -> dict:
        job = self.call(method, params)
        done = self.wait_event("job.finished", timeout=timeout, job=job["id"])
        return done

    def close(self) -> None:
        if self.proc.stdin:
            self.proc.stdin.close()
        try:
            self.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=15)
        if self._own_home:
            remove_tree(self.home)
