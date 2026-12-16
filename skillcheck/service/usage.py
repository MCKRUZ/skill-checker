"""Usage history: every skill run found in Claude Code's session logs, kept in the app's store.

Runs are stored as logged (the name Claude Code used, where and when) and matched to skills only when asked, so a
skill that is later moved or re-imported keeps its history. The store also keeps runs whose log Claude Code has
since deleted, so history only grows."""
from __future__ import annotations

import ctypes
import os
import sys
from bisect import bisect_right
import time
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterator

from .. import claude_code, session_logs, switches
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


SwitchSource = Callable[[], tuple[list, list[Path], str]]     # (switch events, projects, the user's settings file)


class SwitchTimeline:
    """Which skills were switched off where, at any moment of the history (Claude Code's skillOverrides)."""

    def __init__(self, events: list, projects: list[Path], user_file: str) -> None:
        events = [e for e in events if e[1][1] == switches.SKILLS]
        self.times = [_when(at) for at, _key, _value in events]
        self.values: dict[tuple[str, str], list[tuple[int, object]]] = {}
        for i, (_at, (file, _section, name), value) in enumerate(events):
            self.values.setdefault((file, name), []).append((i + 1, value))
        self.projects = sorted(projects, key=lambda p: -len(str(p)))
        self.user = user_file

    def era(self, at: str) -> int:
        return bisect_right(self.times, _when(at)) if self.times else 0

    def _value(self, file: str, name: str, era: int):
        value = None
        for i, v in self.values.get((file, name), []):
            if i > era:
                break
            value = v
        return value

    def project(self, place: str) -> Path | None:
        """The innermost known project holding the folder a run happened in."""
        here = os.path.normcase(place).rstrip("\\/")
        for p in self.projects:
            folder = os.path.normcase(str(p)).rstrip("\\/")
            if here == folder or here.startswith(folder + os.sep):
                return p
        return None

    def off(self, name: str, project: Path | None, era: int) -> bool:
        value = self._value(self.user, name, era)
        for f in switches.project_files(project) if project else []:
            v = self._value(str(f), name, era)
            value = v if v is not None else value
        return value == "off"


class Usage:
    def __init__(self, store: Store, root: Path, loaded: Callable[[], list[Found]] | None = None,
                 pause: float = 0.01, switch_source: SwitchSource | None = None) -> None:
        self.store = store
        self.switch_source = switch_source    # switches over time; a switched-off skill doesn't run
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
        live = [s for s in layout if (s.get("origin") or {}).get("applies") != "aside"]
        return live + [{"id": NOT_IMPORTED + f["ref"], "name": f["name"], "origin": f["origin"]}
                         for f in self.store.get_setting("usage.loaded", []) if f["ref"] not in known_refs]

    @staticmethod
    def _switched(name: str, candidates: list[dict], timeline: SwitchTimeline | None, place: str,
                  era: int) -> list[dict]:
        """The candidates less the personal and project skills that were switched off there and then."""
        bare = name.strip().lstrip("/")
        if timeline is None or ":" in bare or not timeline.off(bare, timeline.project(place), era):
            return candidates       # a plugin:name run names its plugin, which skill switches don't cover
        return [s for s in candidates
                if s["name"] != bare or (s.get("origin") or {}).get("via") in ("plugin", "claude_ai")]

    # ------------------------------------------------------------------ what the board shows
    def _matched(self, skills: list[dict]) -> tuple[list[tuple[str, dict]], dict[str, Counter], list[dict]]:
        events = self.store.all("SELECT name, kind, at, cwd FROM usage_events")
        times, layouts = self._layouts(skills)
        known = {s.get("origin_ref") for layout in layouts for s in layout}
        timeline = SwitchTimeline(*self.switch_source()) if self.switch_source else None
        candidates: dict[int, list[dict]] = {}
        cache: dict[tuple, tuple[str, str | None]] = {}
        matched: list[tuple[str, dict]] = []
        missed: dict[str, Counter] = {"ambiguous": Counter(), "unmatched": Counter(), "not_imported": Counter()}
        for e in events:
            era = bisect_right(times, _when(e["at"])) if times else 0
            place = session_logs.project_of(e["cwd"])
            switch_era = timeline.era(e["at"]) if timeline else 0
            key = (e["name"], place, era, switch_era)
            if key not in cache:
                if era not in candidates:
                    candidates[era] = self._candidates(layouts[era], known)
                live = self._switched(e["name"], candidates[era], timeline, place, switch_era)
                cache[key] = session_logs.resolve(e["name"], e["cwd"], live)
            status, skill_id = cache[key]
            if skill_id and skill_id.startswith(NOT_IMPORTED):
                missed["not_imported"][e["name"]] += 1
                matched.append((skill_id, e))   # kept apart by its key: by_skill counts it, summary doesn't
            elif skill_id:
                matched.append((skill_id, e))
            else:
                missed[status][e["name"]] += 1
        return matched, missed, events

    def by_skill(self, skills: list[dict], now: datetime | None = None) -> dict[str, dict]:
        """For each skill that has run: how often, how recently, how (chosen by Claude or typed), and where. A skill
        on the board is keyed by its id; one Claude Code loads that isn't on the board, by NOT_IMPORTED + its ref."""
        now = now or datetime.now(timezone.utc)
        windows = {f"uses_{d}d": now - timedelta(days=d) for d in (30, 60, 90)}
        stats: dict[str, dict] = {}
        places: dict[str, Counter] = {}
        for skill_id, e in self._matched(skills)[0]:
            s = stats.setdefault(skill_id, {"uses": 0, **dict.fromkeys(windows, 0), "by_claude": 0,
                                            "by_command": 0, "last_used": ""})
            when = _when(e["at"])
            s["uses"] += 1
            for key, since in windows.items():
                s[key] += when >= since
            s["by_claude" if e["kind"] == "claude" else "by_command"] += 1
            if not s["last_used"] or when > _when(s["last_used"]):
                s["last_used"] = e["at"]
            places.setdefault(skill_id, Counter())[session_logs.project_of(e["cwd"])] += 1
        folders = {p for counts in places.values() for p in counts if p}
        names = {str(p): name for p, name in claude_code.project_labels([Path(f) for f in folders]).items()}
        for skill_id, s in stats.items():
            s["projects"] = [{"project": p, "name": names.get(str(Path(p)), "") if p else "", "uses": n}
                             for p, n in places[skill_id].most_common()]
        return stats

    def summary(self, skills: list[dict]) -> dict:
        """How complete the history is: what was read, and the runs that could not be tied to one skill."""
        matched, missed, events = self._matched(skills)
        first = min((e["at"] for e in events), key=_when, default="")
        files = self.store.one("SELECT COUNT(*) AS n FROM usage_files")
        on_board = sum(1 for skill_id, _e in matched if not skill_id.startswith(NOT_IMPORTED))
        return {"runs": len(events), "matched": on_board, "first_run": first,
                "last_scan": self.store.get_setting("usage.last_scan", ""), "files": files["n"] if files else 0,
                **{k: [{"name": n, "uses": c} for n, c in counts.most_common()] for k, counts in missed.items()}}
