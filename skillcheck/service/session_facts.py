"""Waste signals from Claude Code's session logs, kept in the app's store: compactions, failed and blocked tool calls,
hook time and the text hooks add, and tool-server calls (see session_stats). Each log is read once; later reads take
only what was added, so the first read of many gigabytes is the only slow one."""
from __future__ import annotations

import time
from pathlib import Path

from .. import hook_risks, session_logs, session_stats
from ..session_stats import NOT_RECORDED
from .protocol import ApiError
from .store import Store
from .token_usage import _since
from .usage import PROGRESS_EVERY, background_priority

_KEEP = ("INSERT INTO log_facts (key, session, at, kind, name, a, b, c) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
         "ON CONFLICT(key) DO UPDATE SET a = max(a, excluded.a), at = max(at, excluded.at)")
_RECORDED = f"CASE WHEN {{0}} = {NOT_RECORDED} THEN NULL ELSE {{0}} END"


class SessionFacts:
    def __init__(self, store: Store, root: Path, pause: float = 0.01) -> None:
        self.store = store
        self.root = root            # ~/.claude/projects
        self.pause = pause

    # ------------------------------------------------------------------ reading the logs
    def scan(self, job) -> dict:
        with background_priority():
            return self._scan(job)

    def _scan(self, job) -> dict:
        files = session_logs.log_files(self.root)
        known = {r["path"]: r for r in self.store.all("SELECT * FROM fact_files")}
        facts = read = 0
        job.step(f"Reading {len(files)} session logs for waste signals")
        for i, path in enumerate(files, 1):
            if job.cancelled():
                raise ApiError("Reading the logs was stopped. What was read is kept; the next read carries on.")
            if i % PROGRESS_EVERY == 0:
                job.step(f"Read {i} of {len(files)} session logs for waste signals", done=i, total=len(files))
            try:
                found = self._read(path, known.get(str(path)))
            except OSError:
                continue
            if found is None:
                continue
            facts += found
            read += 1
            if self.pause:
                time.sleep(self.pause)
        return {"read": read, "facts": facts}

    def _read(self, path: Path, known: dict | None) -> int | None:
        st = path.stat()
        start = known["read_to"] if known else 0
        if known and known["size"] == st.st_size and known["mtime"] == st.st_mtime_ns:
            return None
        if st.st_size < start:
            start = 0
        found, read_to = session_logs.read_new(path, start, parse=session_stats.in_line)
        with self.store.transaction() as db:
            db.executemany(_KEEP, [(f.key, f.session, f.at, f.kind, f.name, f.a, f.b, f.c) for f in found])
            db.execute("INSERT INTO fact_files (path, size, mtime, read_to) VALUES (?, ?, ?, ?) "
                       "ON CONFLICT(path) DO UPDATE SET size = excluded.size, mtime = excluded.mtime, "
                       "read_to = excluded.read_to", (str(path), st.st_size, st.st_mtime_ns, read_to))
        return len(found)

    # ------------------------------------------------------------------ totals
    def per_session(self, days: int) -> dict[str, dict]:
        """Per session: compactions (and the minutes and tokens they cost), failed and blocked tool calls, hook time
        and the text hooks added. A number the logs never recorded is None, not 0."""
        rows = self.store.all(
            "SELECT session, "
            "SUM(kind = 'compact') AS compactions, "
            f"SUM(CASE WHEN kind = 'compact' THEN {_RECORDED.format('c')} END) AS compact_ms, "
            "SUM(CASE WHEN kind = 'compact' AND a >= 0 AND b >= 0 THEN a - b END) AS compact_dropped, "
            "SUM(kind = 'tool_error') AS tool_errors, "
            "MAX(CASE WHEN kind = 'denials' THEN a END) AS blocked, "
            f"SUM(CASE WHEN kind = 'hook' THEN {_RECORDED.format('a')} END) AS hook_ms, "
            "SUM(CASE WHEN kind = 'hook_text' THEN a END) AS hook_text_chars, "
            "SUM(kind = 'hook_text') AS hook_text_turns, "
            "SUM(kind = 'server_call') AS server_calls "
            "FROM log_facts WHERE at >= ? GROUP BY session", _since(days))
        return {r["session"]: {k: v for k, v in r.items() if k != "session"} for r in rows}

    def hooks(self, days: int) -> list[dict]:
        """Each hook (by its event and command, as the logs name it): runs, time and text added, slowest first."""
        rows = self.store.all(
            "SELECT name, COUNT(*) AS runs, SUM(CASE WHEN a >= 0 THEN a END) AS total_ms, MAX(a) AS max_ms, "
            "SUM(a >= 0) AS timed, SUM(b) AS added_chars FROM log_facts WHERE kind = 'hook' AND at >= ? "
            "GROUP BY name ORDER BY total_ms DESC", _since(days))
        out = []
        for r in rows:
            event, _, command = r["name"].partition("\t")
            out.append({"event": event, "command": hook_risks.masked(command), "runs": r["runs"], "timed": r["timed"],
                        "total_ms": r["total_ms"], "max_ms": r["max_ms"] if r["timed"] else None,
                        "added_chars": r["added_chars"] or 0})
        return out

    def servers(self) -> dict[str, dict]:
        """Each tool server Claude called: how often, and when last (UTC, as logged)."""
        rows = self.store.all("SELECT name, COUNT(*) AS calls, MAX(at) AS last_at FROM log_facts "
                              "WHERE kind = 'server_call' GROUP BY name")
        return {r["name"]: {"calls": r["calls"], "last_at": r["last_at"]} for r in rows}

    def read_state(self) -> dict:
        row = self.store.one("SELECT COUNT(*) AS files FROM fact_files")
        return {"files_read": row["files"] if row else 0}
