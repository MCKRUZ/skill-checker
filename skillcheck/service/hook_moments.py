"""How often a hook's moment happened lately, and how long the hooks at that moment made Claude wait, from the facts
session_facts keeps. Claude Code names its hooks in the logs only as "command hook N", so the cost is the moment's,
not one hook's: the count is of tool calls, answers or compactions, and the wait is the slowest hook of each moment
(Claude Code runs a moment's hooks side by side), never their sum.

Only the after-answer summary lists every hook that ran, so only the Stop wait is exact. Other moments log a run for
some hooks only, so their wait is a lower bound. A moment the logs don't count gives None, never 0."""
from __future__ import annotations

import os
import re
import statistics
from pathlib import Path

from ..session_stats import NOT_RECORDED
from .store import Store
from .token_usage import _since

DAYS = 30
TOOL_EVENTS = ("PreToolUse", "PostToolUse")


def _matches(matcher: str, value: str) -> bool:
    """Claude Code's matcher: empty or * matches everything, otherwise the whole value must match it as a pattern."""
    if matcher in ("", "*"):
        return True
    try:
        return re.fullmatch(matcher, value) is not None
    except re.error:
        return matcher == value


def _folder(path: str) -> str:
    return os.path.normcase(os.path.normpath(path)) if path else ""


def _within(cwd: str, project: str) -> bool:
    """A project's hooks run only in sessions started in that project's folder or below it."""
    if not project:
        return True
    here = _folder(cwd)
    return here == project or here.startswith(project.rstrip(os.sep) + os.sep)


def _sessions_in(store: Store, project: str, since: str) -> set[str]:
    rows = store.all("SELECT DISTINCT session, name FROM log_facts WHERE kind = 'tool_call' AND at >= ?", since)
    return {r["session"] for r in rows if _within(r["name"].partition("\t")[2], project)}


def _happened(store: Store, event: str, matcher: str, project: str, since: str) -> int | None:
    if event in TOOL_EVENTS:
        rows = store.all("SELECT name, COUNT(*) AS n FROM log_facts WHERE kind = 'tool_call' AND at >= ? "
                         "GROUP BY name", since)
        return sum(r["n"] for r in rows if _matches(matcher, r["name"].partition("\t")[0])
                   and _within(r["name"].partition("\t")[2], project))
    if event == "Stop":
        rows = store.all("SELECT name, COUNT(*) AS n FROM log_facts WHERE kind = 'stop' AND at >= ? GROUP BY name",
                         since)
        return sum(r["n"] for r in rows if _within(r["name"], project))
    if event == "PreCompact":
        rows = store.all("SELECT session, name FROM log_facts WHERE kind = 'compact' AND at >= ?", since)
        sessions = _sessions_in(store, project, since) if project else None
        return sum(1 for r in rows if _matches(matcher, r["name"])
                   and (sessions is None or r["session"] in sessions))
    return None


def _waits(store: Store, event: str, matcher: str, project: str, since: str) -> tuple[list[int], bool]:
    if event == "Stop":
        rows = store.all("SELECT name, a FROM log_facts WHERE kind = 'stop' AND at >= ?", since)
        return [r["a"] for r in rows if r["a"] != NOT_RECORDED and _within(r["name"], project)], True
    rows = store.all("SELECT name, a FROM log_facts WHERE kind = 'hook_moment' AND at >= ?", since)
    waits = []
    for r in rows:
        hook_name, _, cwd = r["name"].partition("\t")
        happened_at, _, value = hook_name.partition(":")
        if happened_at == event and r["a"] != NOT_RECORDED and _matches(matcher, value) and _within(cwd, project):
            waits.append(r["a"])
    return waits, False


def moment(store: Store, event: str, matcher: str, project: Path | None, days: int = DAYS) -> dict:
    """{"happened": how many times the moment came in `days` (None when the logs don't count it),
    "wait": {"moments", "typical_ms", "worst_ms", "exact"} or None when no run of it was logged}.
    `project` limits both to that project's sessions, for a hook from a project's settings."""
    since = _since(days)
    folder = _folder(str(project)) if project else ""
    waits, exact = _waits(store, event, matcher, folder, since)
    wait = {"moments": len(waits), "typical_ms": round(statistics.median(waits)), "worst_ms": max(waits),
            "exact": exact} if waits else None
    return {"happened": _happened(store, event, matcher, folder, since), "wait": wait, "days": days}
