"""A hook's history: its script's file dates, its first and last commit when the script sits in a git work tree, and
when a project hook was added to its settings file when that file is in git. Git runs with no window and a time
limit; a folder outside git, or git missing, gives None rather than a guess.

A file's creation date is what the disk says. OneDrive and copies can reset it, so it is "file created", not
"hook added".
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from . import runner

GIT_SECONDS = 15
# The repos read here are often someone else's, and a repo's own config can name programs git runs: a diff converter,
# a file monitor, a signature checker, a pager. These switch every such hook off for the one call.
SAFE = ("-c", "core.fsmonitor=false", "-c", "safe.bareRepository=explicit", "-c", "log.showSignature=false",
        "-c", "core.pager=cat", "-c", "diff.external=", "-c", "core.hooksPath=")
SAFE_LOG = ("--no-textconv", "--no-ext-diff", "--no-show-signature")
# A partly downloaded repo fetches what it lacks on demand, through a program its config names. These stop any
# fetch: the environment wins over the repo's own config.
OFFLINE = {"GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "none", "GIT_TERMINAL_PROMPT": "0"}


def _when(seconds: float | None) -> str | None:
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat() if seconds else None


def _git(folder: Path, *args: str) -> list[str] | None:
    """Git's output words, or None when it failed: outside a work tree, or git missing. Each launch costs a few
    tenths of a second here, so each question is asked with one."""
    if str(folder).startswith(("\\\\", "//")):     # a network share: never ask git to go there
        return None
    command, *rest = args
    extra = SAFE_LOG if command == "log" else ()
    res = runner.run(["git", *SAFE, "-C", str(folder), command, *extra, *rest], timeout=GIT_SECONDS, env=OFFLINE)
    return res.stdout.split() if res.rc == 0 else None


def history(script: Path | None) -> dict:
    """{"file": {"created", "changed"} or None, "git": {"first", "last", "commits"} or None}."""
    if script is None or not script.is_file():
        return {"file": None, "git": None}
    st = script.stat()
    born = getattr(st, "st_birthtime", None) or (st.st_ctime if os.name == "nt" else None)
    return {"file": {"created": _when(born), "changed": _when(st.st_mtime)}, "git": _commits(script)}


def _commits(script: Path) -> dict | None:
    dates = _git(script.parent, "log", "--follow", "--format=%cI", "--", script.name)
    if not dates:
        return None
    return {"first": dates[-1], "last": dates[0], "commits": len(dates)}


def added(settings: Path, command: str) -> str | None:
    """When the commit that first put this command into the settings file was made, or None."""
    if not command or not settings.is_file():
        return None
    needle = json.dumps(command)[1:-1]          # as it is written inside the JSON file
    dates = _git(settings.parent, "log", "--reverse", "--format=%cI", "-S", needle, "--", settings.name)
    return dates[0] if dates else None
