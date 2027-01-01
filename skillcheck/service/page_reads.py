"""Keeps the pages quick to fill when many are asked for at once, as when the app opens.

Page requests that arrive together answer from one shared read of Claude Code's files (shared_reads.py). Any request
that may change something, and any event that says something changed, drops what was read so far: whatever is read
after it is read afresh, by pages asked for later and by those still being answered. Background work waits until the
pages asked for have been answered.
"""
from __future__ import annotations

import threading
import time
import weakref
from collections.abc import Callable
from typing import Any

from ..shared_reads import Reads, within

# Requests that fill a page, and change nothing.
PAGES = frozenset({"skills.list", "skills.inventory", "projects.list", "parts.list", "memory.list", "hooks.list",
                   "permissions.list", "plugins.list", "servers.list", "setup.view", "usage.summary"})
# Also asked for while the app opens. None changes what a page shows by the time it is answered: a scan only starts
# a job, whose end is announced by an event. Every method not named here counts as a change.
HARMLESS = frozenset({"app.info", "jobs.list", "usage.scan", "tokens.scan", "tokens.badge", "tokens.state"})
NO_CHANGE_EVENTS = frozenset({"engine.ready", "job.started", "job.progress"})
TOGETHER_S = 1.0        # requests this close together share a read
LONGEST_WAIT_S = 60.0   # background work starts by then, however busy the pages are


def _is(method: Any, names: frozenset[str]) -> bool:
    return isinstance(method, str) and method in names      # a malformed request can name anything


class PageReads:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._changed = threading.Condition()
        self._reads: Reads | None = None        # what a request arriving now would share
        self._live: weakref.WeakSet[Reads] = weakref.WeakSet()      # every one a request still answers from
        self._began = 0.0
        self._open = 0          # page requests not answered yet

    def arrived(self, method: Any) -> Reads | None:
        """Call as a request arrives, before it waits for a free thread; hand the result to `answer`."""
        with self._changed:
            if not _is(method, PAGES):
                return None
            self._open += 1
            if self._reads is None or self._clock() - self._began > TOGETHER_S:
                self._reads, self._began = Reads(), self._clock()
                self._live.add(self._reads)
            return self._reads

    def answer(self, method: Any, reads: Reads | None, run: Callable[[], Any]) -> Any:
        """Run one request. What was read before a change is dropped by the time its reply goes out."""
        try:
            with within(reads):
                return run()
        finally:
            if _is(method, PAGES):
                with self._changed:
                    self._open -= 1
                    self._changed.notify_all()
            elif not _is(method, HARMLESS):
                self.forget()

    def on_event(self, name: str) -> None:
        if name not in NO_CHANGE_EVENTS:
            self.forget()

    def forget(self) -> None:
        with self._changed:
            self._reads = None
            for reads in self._live:
                reads.forget()

    def busy(self) -> bool:
        with self._changed:
            return self._open > 0

    def wait(self, cancelled: Callable[[], bool] = lambda: False) -> None:
        """Hold background work back until the pages asked for are answered."""
        end = self._clock() + LONGEST_WAIT_S
        with self._changed:
            while self._open > 0 and not cancelled() and self._clock() < end:
                self._changed.wait(0.25)
