"""Waste signals from Claude Code's session logs, kept in the app's store: compactions, failed and blocked tool calls,
hook time and the text hooks add, and tool-server calls (see session_stats). Each log is read once; later reads take
only what was added, so the first read of many gigabytes is the only slow one."""
from __future__ import annotations

import json
import time
from pathlib import Path

from .. import hook_risks, session_logs, session_stats
from ..session_stats import NOT_RECORDED, Fact
from .protocol import ApiError
from .store import Store
from .token_usage import _since
from .usage import PROGRESS_EVERY, background_priority

READ_ALL = "facts.read_all"   # the reader version of the last whole read
_KEEP = ("INSERT INTO log_facts (key, session, at, kind, name, a, b, c) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
         "ON CONFLICT(key) DO UPDATE SET a = max(a, excluded.a), at = max(at, excluded.at)")
# Facts made per tool call or per moment are many, and only the last month is shown (hook_moments), so older ones go.
SHORT_LIVED = ("tool_call", "hook_moment", "stop")
KEEP_DAYS = 35
_FORGET = f"DELETE FROM log_facts WHERE kind IN ({', '.join('?' * len(SHORT_LIVED))}) AND at < ?"
_RECORDED = f"CASE WHEN {{0}} = {NOT_RECORDED} THEN NULL ELSE {{0}} END"


def _latest_sightings(found: list[Fact]) -> list[Fact]:
    """A log lists the same few hundred tools at every turn: keep each tool's and server's last sighting only."""
    latest: dict[str, Fact] = {}
    rest = []
    for f in found:
        if f.kind in ("tool_seen", "server_seen"):
            if f.key not in latest or f.at > latest[f.key].at:
                latest[f.key] = f
        else:
            rest.append(f)
    return rest + list(latest.values())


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
        self._new_reader()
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
        with self.store.transaction() as db:
            db.execute(_FORGET, (*SHORT_LIVED, _since(KEEP_DAYS)))
        self.store.set_setting(READ_ALL, str(session_stats.READER))
        return {"read": read, "facts": facts}

    def _new_reader(self) -> None:
        """When the reader learns a new fact, read every log again from the start. Facts already kept are matched by
        key, so nothing counts twice. Forgetting is done once, so a stopped re-read carries on next time."""
        if self.store.get_setting("facts.reader") == str(session_stats.READER):
            return
        with self.store.transaction() as db:
            db.execute("DELETE FROM fact_files")
            # Failures were once kept under their call's bare id, which a failed server call's own record took first.
            # Relabel the ones kept, so the re-read matches them and adds only those that were lost.
            db.execute("UPDATE log_facts SET key = 'error:' || key "
                       "WHERE kind = 'tool_error' AND key NOT LIKE 'error:%'")
            db.execute("DELETE FROM settings WHERE key = ?", (READ_ALL,))
            db.execute("INSERT INTO settings (key, value_json) VALUES ('facts.reader', ?) "
                       "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
                       (json.dumps(str(session_stats.READER)),))

    def _read(self, path: Path, known: dict | None) -> int | None:
        st = path.stat()
        start = known["read_to"] if known else 0
        if known and known["size"] == st.st_size and known["mtime"] == st.st_mtime_ns:
            return None
        if st.st_size < start:
            start = 0
        found, read_to = session_logs.read_new(path, start, parse=session_stats.in_line)
        oldest = _since(KEEP_DAYS)
        found = [f for f in _latest_sightings(found) if f.kind not in SHORT_LIVED or f.at >= oldest]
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

    def caught_up(self) -> bool:
        """Whether a whole read has finished since the reader last changed. Until then the facts hold only the logs
        read so far, and a tool used this week can look gone."""
        return self.store.get_setting(READ_ALL) == str(session_stats.READER)

    def tools_seen(self) -> dict[str, str]:
        """Each tool a session was given or called, by full name, and when it was last seen (UTC, as logged)."""
        return {r["name"]: r["at"] for r in self.store.all("SELECT name, at FROM log_facts WHERE kind = 'tool_seen'")}

    def servers_seen(self) -> dict[str, str]:
        """Tool servers known to have been there without a tool to show for it (still starting, waiting for
        sign-in, failing), as Claude Code names them, with when last seen."""
        return {r["name"]: r["at"] for r in self.store.all(
            "SELECT name, MAX(at) AS at FROM log_facts WHERE kind = 'server_seen' GROUP BY name")}

    def read_state(self) -> dict:
        row = self.store.one("SELECT COUNT(*) AS files FROM fact_files")
        return {"files_read": row["files"] if row else 0}
