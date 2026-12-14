"""Usage history: every skill run found in Claude Code's session logs, kept in the app's store.

Runs are stored as logged (the name Claude Code used, where and when) and matched to skills only when asked, so a
skill that is later moved or re-imported keeps its history. The store also keeps runs whose log Claude Code has
since deleted, so history only grows."""
from __future__ import annotations

import ctypes
import sys
from bisect import bisect_right
import time
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterator

from .. import session_logs
from ..claude_code import Found
from .protocol import ApiError
from .store import Store, now as local_now

PROGRESS_EVERY = 250
NOT_IMPORTED = "not-imported:"
THREAD_MODE_BACKGROUND_BEGIN = 0x00010000
THREAD_MODE_BACKGROUND_END = 0x00020000


@contextmanager
def background_priority() -> Iterator[None]:
    """On Windows, run this thread at background CPU and disk priority, so reading gigabytes of logs never slows
    what the user is doing. Elsewhere, and if Windows refuses, it runs as it is."""
    if sys.platform != "win32":
        yield
        return
    kernel = ctypes.windll.kernel32
    lowered = bool(kernel.SetThreadPriority(kernel.GetCurrentThread(), THREAD_MODE_BACKGROUND_BEGIN))
    try:
        yield
    finally:
        if lowered:
            kernel.SetThreadPriority(kernel.GetCurrentThread(), THREAD_MODE_BACKGROUND_END)


def _when(at: str) -> datetime:
    return datetime.fromisoformat(at.replace("Z", "+00:00"))


class Usage:
    def __init__(self, store: Store, root: Path, loaded: Callable[[], list[Found]] | None = None,
                 pause: float = 0.01) -> None:
        self.store = store
        self.root = root            # ~/.claude/projects
        self.loaded = loaded        # every skill Claude Code loads, imported or not
        self.pause = pause          # rest between log files, so a first scan of many GB doesn't hog the disk

    # ------------------------------------------------------------------ reading the logs
    def scan(self, job) -> dict:
        with background_priority():
            return self._scan(job)

    def _scan(self, job) -> dict:
        files = session_logs.log_files(self.root)
        known = {r["path"]: r for r in self.store.all("SELECT * FROM usage_files")}
        new_runs = read = unreadable = 0
        job.step(f"Reading {len(files)} session logs for skill runs")
        for i, path in enumerate(files, 1):
            if job.cancelled():
                raise ApiError("Usage scan cancelled")
            if i % PROGRESS_EVERY == 0:
                job.step(f"Read {i} of {len(files)} session logs; {new_runs} new skill run(s)")
            try:
                added = self._read(path, known.get(str(path)))
            except OSError:
                unreadable += 1
                continue
            if added is None:
                continue
            new_runs += added
            read += 1
            if self.pause:
                time.sleep(self.pause)
        self._remember_loaded()
        self.store.set_setting("usage.last_scan", local_now())
        job.step(f"Found {new_runs} new skill run(s) in {read} changed log(s)"
                 + (f"; {unreadable} log(s) could not be read" if unreadable else ""))
        return {"files": len(files), "read": read, "new_runs": new_runs, "unreadable": unreadable}

    def _read(self, path: Path, known: dict | None) -> int | None:
        """Read what is new in one log; None when nothing changed since last time."""
        st = path.stat()
        start = known["read_to"] if known else 0
        if known and known["size"] == st.st_size and known["mtime"] == st.st_mtime_ns:
            return None
        if st.st_size < start:          # rewritten: read it all again (runs already stored are not added twice)
            start = 0
        events, read_to = session_logs.read_new(path, start)
        with self.store.transaction() as db:
            before = db.total_changes
            db.executemany("INSERT OR IGNORE INTO usage_events (id, name, kind, at, cwd, session) "
                           "VALUES (?, ?, ?, ?, ?, ?)",
                           [(e.id, e.name, e.kind, e.at, e.cwd, e.session) for e in events])
            added = db.total_changes - before
            db.execute("INSERT INTO usage_files (path, size, mtime, read_to) VALUES (?, ?, ?, ?) "
                       "ON CONFLICT(path) DO UPDATE SET size = excluded.size, mtime = excluded.mtime, "
                       "read_to = excluded.read_to", (str(path), st.st_size, st.st_mtime_ns, read_to))
        return added

    def _remember_loaded(self) -> None:
        """Keep the list of skills Claude Code loads (slow to make, so once per scan). A copy that is not on the board,
        such as one the import skipped as too large, still outranks a same-named copy that is."""
        if not self.loaded:
            return
        try:
            found = self.loaded()
        except OSError:
            return
        self.store.set_setting("usage.loaded", [{"ref": f.ref, "name": Path(f.rel).name or f.path.name,
                                                 "origin": f.origin} for f in found])

    def _layouts(self, skills: list[dict]) -> tuple[list[datetime], list[list[dict]]]:
        """Where each skill was over time. A retire or move changes where Claude Code finds a skill, so a run is
        matched against the layout in force when it ran: layouts[i] holds after the first i events. An undo is an
        event of its own, so the time a change was in effect keeps its runs."""
        events = []
        for c in self.store.all("SELECT skill_id, at, undone_at, before_json, after_json FROM reorg_changes"):
            events.append((_when(c["at"]), c["skill_id"], c["before"]))
            if c["undone_at"]:
                events.append((_when(c["undone_at"]), c["skill_id"], c["after"]))
        events.sort(key=lambda e: e[0])
        layouts = [skills]
        for _at, skill_id, earlier in reversed(events):
            layouts.insert(0, [{**s, **earlier} if s["id"] == skill_id else s for s in layouts[0]])
        return [e[0] for e in events], layouts

    def _candidates(self, layout: list[dict], known_refs: set) -> list[dict]:
        live = [s for s in layout if (s.get("origin") or {}).get("applies") != "retired"]
        return live + [{"id": NOT_IMPORTED + f["ref"], "name": f["name"], "origin": f["origin"]}
                       for f in self.store.get_setting("usage.loaded", []) if f["ref"] not in known_refs]

    # ------------------------------------------------------------------ what the board shows
    def _matched(self, skills: list[dict]) -> tuple[list[tuple[str, dict]], dict[str, Counter], list[dict]]:
        events = self.store.all("SELECT name, kind, at, cwd FROM usage_events")
        times, layouts = self._layouts(skills)
        known = {s.get("origin_ref") for layout in layouts for s in layout}
        candidates: dict[int, list[dict]] = {}
        cache: dict[tuple[str, str, int], tuple[str, str | None]] = {}
        matched: list[tuple[str, dict]] = []
        missed: dict[str, Counter] = {"ambiguous": Counter(), "unmatched": Counter(), "not_imported": Counter()}
        for e in events:
            era = bisect_right(times, _when(e["at"])) if times else 0
            key = (e["name"], session_logs.project_of(e["cwd"]), era)
            if key not in cache:
                if era not in candidates:
                    candidates[era] = self._candidates(layouts[era], known)
                cache[key] = session_logs.resolve(e["name"], e["cwd"], candidates[era])
            status, skill_id = cache[key]
            if skill_id and skill_id.startswith(NOT_IMPORTED):
                missed["not_imported"][e["name"]] += 1
            elif skill_id:
                matched.append((skill_id, e))
            else:
                missed[status][e["name"]] += 1
        return matched, missed, events

    def by_skill(self, skills: list[dict], now: datetime | None = None) -> dict[str, dict]:
        """For each skill that has run: how often, how recently, how (chosen by Claude or typed), and where."""
        now = now or datetime.now(timezone.utc)
        month, quarter = now - timedelta(days=30), now - timedelta(days=90)
        stats: dict[str, dict] = {}
        places: dict[str, Counter] = {}
        for skill_id, e in self._matched(skills)[0]:
            s = stats.setdefault(skill_id, {"uses": 0, "uses_30d": 0, "uses_90d": 0, "by_claude": 0,
                                            "by_command": 0, "last_used": ""})
            when = _when(e["at"])
            s["uses"] += 1
            s["uses_30d"] += when >= month
            s["uses_90d"] += when >= quarter
            s["by_claude" if e["kind"] == "claude" else "by_command"] += 1
            if not s["last_used"] or when > _when(s["last_used"]):
                s["last_used"] = e["at"]
            places.setdefault(skill_id, Counter())[session_logs.project_of(e["cwd"])] += 1
        for skill_id, s in stats.items():
            s["projects"] = [{"project": p, "uses": n} for p, n in places[skill_id].most_common()]
        return stats

    def summary(self, skills: list[dict]) -> dict:
        """How complete the history is: what was read, and the runs that could not be tied to one skill."""
        matched, missed, events = self._matched(skills)
        first = min((e["at"] for e in events), key=_when, default="")
        files = self.store.one("SELECT COUNT(*) AS n FROM usage_files")
        return {"runs": len(events), "matched": len(matched), "first_run": first,
                "last_scan": self.store.get_setting("usage.last_scan", ""), "files": files["n"] if files else 0,
                **{k: [{"name": n, "uses": c} for n, c in counts.most_common()] for k, counts in missed.items()}}
