"""Tokens and their cost at API prices: every reply Claude wrote in Claude Code, read from its session logs and kept in
the app's store, so history only grows even after Claude Code deletes old logs.

Each reply is priced by the model that wrote it. The figures are what the API would charge, not what a subscription
costs. Totals are made here; the page gets them ready to show, never one row per reply."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from .. import claude_code, session_logs, token_logs
from ..model_prices import PRICES_AS_OF, PRICES_URL, Tokens, cost
from ..token_logs import Reply, Title
from .protocol import ApiError
from .store import Store, now as local_now
from .usage import PROGRESS_EVERY, background_priority

PAGE = 50
FIELDS = ("input", "output", "cache_read", "cache_5m", "cache_1h")
_SUMS = ", ".join(f"SUM({f}) AS {f}" for f in FIELDS) + ", COUNT(*) AS replies"
_PRICED_BY = "model, speed, geo, long"
_REPLIES = "token_replies JOIN token_sessions USING (session)"
_SESSION_START = (
    "INSERT INTO token_sessions (session, project, first_at) VALUES (?, ?, ?) ON CONFLICT(session) DO UPDATE SET "
    "project = CASE WHEN first_at = '' OR excluded.first_at < first_at THEN excluded.project ELSE project END, "
    "first_at = CASE WHEN first_at = '' OR excluded.first_at < first_at THEN excluded.first_at ELSE first_at END")
_LOCAL_DAY = "strftime('%Y-%m-%d', at, 'localtime')"
_LOCAL_HOUR = "CAST(strftime('%H', at, 'localtime') AS INTEGER)"


def _empty() -> dict[str, Any]:
    return {**{f: 0 for f in FIELDS}, "tokens": 0, "replies": 0, "cost": 0.0, "unpriced": 0}


def _add(total: dict, row: dict) -> None:
    tokens = Tokens(**{f: row[f] or 0 for f in FIELDS})
    for f in FIELDS:
        total[f] += getattr(tokens, f)
    total["tokens"] += tokens.total
    total["replies"] += row["replies"]
    dollars = cost(row["model"], tokens, row["speed"], row["geo"], bool(row["long"]))
    if dollars is None:
        total["unpriced"] += tokens.total
    else:
        total["cost"] += dollars


def _fold(rows: Iterable[dict], key: Callable[[dict], Any]) -> dict[Any, dict]:
    """Totals per key from rows summed per price group, each group priced by its own model."""
    out: dict[Any, dict] = {}
    for row in rows:
        _add(out.setdefault(key(row), _empty()), row)
    for total in out.values():
        total["cost"] = round(total["cost"], 4)
    return out


def _since(days: int) -> str:
    """The earliest reply time a window of `days` covers, in the log's own UTC form; '' covers everything."""
    if days <= 0:
        return ""
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")


class TokenUsage:
    def __init__(self, store: Store, root: Path, pause: float = 0.01) -> None:
        self.store = store
        self.root = root            # ~/.claude/projects
        self.pause = pause          # rest between log files, so a first read of many GB doesn't hog the disk

    # ------------------------------------------------------------------ reading the logs
    def scan(self, job) -> dict:
        with background_priority():
            return self._scan(job)

    def _scan(self, job) -> dict:
        files = session_logs.log_files(self.root)
        self._new_reader()
        known = {r["path"]: r for r in self.store.all("SELECT * FROM token_files")}
        replies = read = unreadable = 0
        job.step(f"Reading {len(files)} session logs for tokens")
        for i, path in enumerate(files, 1):
            if job.cancelled():
                raise ApiError("Reading tokens was stopped. What was read is kept; the next read carries on.")
            if i % PROGRESS_EVERY == 0:
                job.step(f"Read {i} of {len(files)} session logs", done=i, total=len(files))
            try:
                found = self._read(path, known.get(str(path)))
            except OSError:
                unreadable += 1
                continue
            if found is None:
                continue
            replies += found
            read += 1
            if self.pause:
                time.sleep(self.pause)
        self.store.set_setting("tokens.last_scan", local_now())
        job.step(f"Read {replies} replies in {read} changed log(s)"
                 + (f"; {unreadable} log(s) could not be read" if unreadable else ""))
        return {"files": len(files), "read": read, "replies": replies, "unreadable": unreadable}

    def _new_reader(self) -> None:
        """When the logs are read a new way, read every one again from the start. A reply already kept keeps the larger
        of each number, so nothing counts twice. Forgetting is done once, so a stopped re-read carries on next time."""
        if self.store.get_setting("tokens.reader") == token_logs.READER:
            return
        with self.store.transaction() as db:
            db.execute("DELETE FROM token_files")
            db.execute("INSERT INTO settings (key, value_json) VALUES ('tokens.reader', ?) "
                       "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json", (str(token_logs.READER),))

    def _read(self, path: Path, known: dict | None) -> int | None:
        """Read what is new in one log; None when nothing changed since last time."""
        st = path.stat()
        start = known["read_to"] if known else 0
        if known and known["size"] == st.st_size and known["mtime"] == st.st_mtime_ns:
            return None
        if st.st_size < start:          # rewritten: read it all again (replies already kept are not counted twice)
            start = 0
        found, read_to = session_logs.read_new(path, start, parse=token_logs.in_line)
        replies = [f for f in found if isinstance(f, Reply)]
        titles = [f for f in found if isinstance(f, Title)]
        with self.store.transaction() as db:
            db.executemany(
                "INSERT INTO token_replies (key, session, at, model, input, output, cache_read, cache_5m, "
                "cache_1h, speed, geo, agent, long) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET " + ", ".join(f"{f} = max({f}, excluded.{f})" for f in FIELDS),
                [(r.key, r.session, r.at, r.model, r.tokens.input, r.tokens.output, r.tokens.cache_read,
                  r.tokens.cache_5m, r.tokens.cache_1h, r.speed, r.geo, int(r.agent), int(r.long)) for r in replies])
            # A session belongs to the project it started in: the folder of its earliest reply, whichever log has it.
            db.executemany(_SESSION_START, [(r.session, session_logs.project_of(r.cwd), r.at) for r in replies])
            for t in titles:
                db.execute(f"INSERT INTO token_sessions (session, {t.kind}) VALUES (?, ?) "
                           f"ON CONFLICT(session) DO UPDATE SET {t.kind} = excluded.{t.kind}", (t.session, t.text))
            db.execute("INSERT INTO token_files (path, size, mtime, read_to) VALUES (?, ?, ?, ?) "
                       "ON CONFLICT(path) DO UPDATE SET size = excluded.size, mtime = excluded.mtime, "
                       "read_to = excluded.read_to", (str(path), st.st_size, st.st_mtime_ns, read_to))
        return len(replies)

    def state(self) -> dict:
        """Whether the logs were read, and how much is left to read, so the page can say what a read will take."""
        known = {r["path"]: r["read_to"] for r in self.store.all("SELECT path, read_to FROM token_files")}
        files = session_logs.log_files(self.root)
        size = unread = 0
        for path in files:
            try:
                bytes_ = path.stat().st_size
            except OSError:
                continue
            size += bytes_
            unread += max(bytes_ - known.get(str(path), 0), 0)
        replies = self.store.one("SELECT COUNT(*) AS n FROM token_replies")
        return {"last_scan": self.store.get_setting("tokens.last_scan", ""), "logs": len(files), "bytes": size,
                "unread_bytes": unread, "replies": replies["n"] if replies else 0,
                "prices_as_of": PRICES_AS_OF, "prices_url": PRICES_URL}

    # ------------------------------------------------------------------ what the pages show
    def _rows(self, extra: str, since: str, where: str = "", *args: Any) -> list[dict]:
        cols = f"{extra}, " if extra else ""
        group = f"{extra.split(' AS ')[-1]}, " if extra else ""
        return self.store.all(f"SELECT {cols}{_PRICED_BY}, {_SUMS} FROM {_REPLIES} WHERE at >= ? {where} "
                              f"GROUP BY {group}{_PRICED_BY}", since, *args)

    def badge(self) -> dict:
        """The sidebar's figure: the last 30 days at API prices."""
        total = _fold(self._rows("", _since(30)), lambda _r: "all").get("all", _empty())
        return {"read": bool(self.store.get_setting("tokens.last_scan", "")), "cost": total["cost"],
                "tokens": total["tokens"], "unpriced": total["unpriced"]}

    def overview(self, days: int) -> dict:
        since = _since(days)
        groups = self._rows("", since)
        total = _fold(groups, lambda _r: "all").get("all", _empty())
        by_model = _fold(groups, lambda r: r["model"])
        by_day = _fold(self._rows(f"{_LOCAL_DAY} AS day", since), lambda r: r["day"])
        by_hour = _fold(self._rows(f"{_LOCAL_HOUR} AS hour", since), lambda r: r["hour"])
        span = self.store.one("SELECT COUNT(DISTINCT session) AS sessions, COUNT(DISTINCT project) AS projects, "
                              f"MIN(at) AS first, MAX(at) AS last FROM {_REPLIES} WHERE at >= ?", since) or {}
        agents = _fold(self._rows("", since, "AND agent = 1"), lambda _r: "all").get("all", _empty())
        return {"days": days, "total": total, "agent_tokens": agents["tokens"], "agent_cost": agents["cost"],
                "sessions": span.get("sessions") or 0, "projects": span.get("projects") or 0,
                "first": span.get("first") or "", "last": span.get("last") or "",
                "by_model": sorted(({"model": m, **t} for m, t in by_model.items()), key=lambda m: -m["tokens"]),
                "by_day": [{"day": d, **by_day[d]} for d in sorted(by_day)],
                "by_hour": [{"hour": h, **by_hour.get(h, _empty())} for h in range(24)],
                "prices_as_of": PRICES_AS_OF}

    def _names(self, projects: Iterable[str]) -> dict[str, str]:
        found = claude_code.project_labels([Path(p) for p in projects if p])
        return {str(p): name for p, name in found.items()}

    def projects(self, days: int) -> list[dict]:
        since = _since(days)
        totals = _fold(self._rows("project", since), lambda r: r["project"])
        spans = {r["project"]: r for r in self.store.all(
            f"SELECT project, COUNT(DISTINCT session) AS sessions, MAX(at) AS last FROM {_REPLIES} "
            "WHERE at >= ? GROUP BY project", since)}
        names = self._names(totals)
        rows = [{"project": p, "name": names.get(str(Path(p)), "") if p else "", "sessions": spans[p]["sessions"],
                 "last": spans[p]["last"], **t} for p, t in totals.items()]
        return sorted(rows, key=lambda r: (-r["cost"], -r["tokens"]))

    def sessions(self, days: int, project: str | None = None, query: str = "", offset: int = 0) -> dict:
        """Sessions with a reply in the window, newest first, a page at a time, with each session's whole total."""
        spans = self.store.all("SELECT session, MIN(at) AS first, MAX(at) AS last, MAX(project) AS project "
                               f"FROM {_REPLIES} GROUP BY session HAVING MAX(at) >= ?", _since(days))
        titles = {r["session"]: r for r in self.store.all("SELECT * FROM token_sessions")}
        names = self._names({s["project"] for s in spans})
        rows = [self._session_row(s, titles.get(s["session"]), names) for s in spans]
        if project is not None:
            rows = [r for r in rows if r["project"] == project]
        words = query.strip().lower()
        if words:
            rows = [r for r in rows if words in f"{r['title']} {r['name']} {r['project']} {r['session']}".lower()]
        rows.sort(key=lambda r: r["last"], reverse=True)
        page = rows[max(offset, 0):max(offset, 0) + PAGE]
        totals = self.session_totals([r["session"] for r in page])
        return {"total": len(rows), "offset": offset, "page_size": PAGE,
                "sessions": [{**r, **totals.get(r["session"], _empty())} for r in page]}

    @staticmethod
    def _session_row(span: dict, title: dict | None, names: dict[str, str]) -> dict:
        project = span["project"] or ""
        return {"session": span["session"], "title": (title or {}).get("custom") or (title or {}).get("ai") or "",
                "project": project, "name": names.get(str(Path(project)), "") if project else "",
                "first": span["first"], "last": span["last"]}

    def cost_since(self, since: str) -> float:
        """Dollars at API prices for every reply at or after `since` (the log's UTC form)."""
        return _fold(self._rows("", since), lambda _r: "all").get("all", _empty())["cost"]

    def session_totals(self, sessions: list[str]) -> dict[str, dict]:
        if not sessions:
            return {}
        marks = ", ".join("?" * len(sessions))
        return _fold(self._rows("session", "", f"AND session IN ({marks})", *sessions), lambda r: r["session"])

    def session(self, session: str) -> dict:
        span = self.store.one("SELECT session, MIN(at) AS first, MAX(at) AS last, MAX(project) AS project "
                              f"FROM {_REPLIES} WHERE session = ? GROUP BY session", session)
        if not span:
            raise ApiError("No replies are recorded for this session.")
        title = self.store.one("SELECT * FROM token_sessions WHERE session = ?", session)
        row = self._session_row(span, title, self._names([span["project"]]))
        where = "AND session = ?"
        groups = self._rows("", "", where, session)
        total = _fold(groups, lambda _r: "all")["all"]
        by_model = _fold(groups, lambda r: r["model"])
        by_day = _fold(self._rows(f"{_LOCAL_DAY} AS day", "", where, session), lambda r: r["day"])
        agents = _fold(self._rows("", "", where + " AND agent = 1", session), lambda _r: "all").get("all", _empty())
        skills = self.store.all("SELECT name, kind, at FROM usage_events WHERE session = ? ORDER BY at", session)
        return {**row, "total": total, "agent_tokens": agents["tokens"], "agent_cost": agents["cost"],
                "by_model": sorted(({"model": m, **t} for m, t in by_model.items()), key=lambda m: -m["tokens"]),
                "by_day": [{"day": d, **by_day[d]} for d in sorted(by_day)], "skills": skills,
                "prices_as_of": PRICES_AS_OF}
