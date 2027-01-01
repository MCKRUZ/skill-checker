"""Reads shared by callers that ask at the same moment.

Opening the app asks for every page at once, and the pages rest on the same things: Claude Code's projects, plugins,
skills and settings. A function marked @shared runs once per Reads: the first caller does the work, and the others,
on any thread, wait for its result. Outside `within(reads)` a marked function is an ordinary call, and nothing is
remembered. Results are handed to several callers, so nobody may change one.
"""
from __future__ import annotations

import functools
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from contextlib import contextmanager
from pathlib import Path
from typing import Any

_here = threading.local()       # .reads: the Reads this thread answers from


class Reads:
    """What one burst of callers has read so far."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._results: dict[tuple, Future] = {}

    def get(self, key: tuple, read: Callable[[], Any]) -> Any:
        with self._lock:
            result = self._results.get(key)
            first = result is None
            if result is None:
                result = self._results[key] = Future()
        if first:
            try:
                result.set_result(read())
            except BaseException as e:  # noqa: BLE001 - the callers waiting for it get the same failure
                result.set_exception(e)
        return result.result()

    def forget(self) -> None:
        """Read everything afresh from here on, also for callers that began earlier."""
        with self._lock:
            self._results = {}


@contextmanager
def within(reads: Reads | None) -> Iterator[None]:
    """Answer this thread's marked calls from `reads` (None: each call does its own work)."""
    before = getattr(_here, "reads", None)
    _here.reads = reads
    try:
        yield
    finally:
        _here.reads = before


def shared(f: Callable) -> Callable:
    name = (f.__module__, f.__qualname__)

    @functools.wraps(f)
    def call(*args: Any) -> Any:
        reads = getattr(_here, "reads", None)
        if reads is None:
            return f(*args)
        # Two Paths that differ only in case are equal on Windows, yet can give different text back.
        return reads.get((*name, *(str(a) if isinstance(a, Path) else a for a in args)), lambda: f(*args))
    return call
