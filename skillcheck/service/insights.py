"""What Claude Code's /insights wrote about your sessions, read where it left it (~/.claude/usage-data).

Read only: nothing here is changed, copied or kept. skillcheck never runs /insights, because a run spends your plan's
allowance. The judged sessions keep only the fields listed below; the words you typed (kept by Claude Code in
session-meta/) are never read."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable

from .protocol import ApiError

REPORT = re.compile(r"report-(\d{4})-(\d{2})-(\d{2})-(\d{2})(\d{2})(\d{2})\.html")
MAX_REPORT_BYTES = 5_000_000
MAX_TEXT = 2_000
OUTCOMES = ("fully_achieved", "mostly_achieved", "partially_achieved", "not_achieved")
WORKED = ("fully_achieved", "mostly_achieved")
TEXTS = {"goal": "underlying_goal", "summary": "brief_summary", "outcome": "outcome",
         "helpfulness": "claude_helpfulness", "session_type": "session_type", "success": "primary_success",
         "friction_detail": "friction_detail"}
COUNTS = {"friction": "friction_counts", "satisfaction": "user_satisfaction_counts", "goals": "goal_categories"}

Costs = Callable[[list[str]], dict[str, dict]]


def _text(value: Any) -> str:
    return value.strip()[:MAX_TEXT] if isinstance(value, str) else ""


def _counts(value: Any) -> dict[str, int]:
    if not isinstance(value, dict):
        return {}
    return {str(k)[:100]: v for k, v in value.items() if isinstance(v, int) and not isinstance(v, bool) and v > 0}


def _kept(raw: dict) -> dict:
    """The fields shown, each checked for its type; anything else in the file is left behind."""
    return {**{key: _text(raw.get(field)) for key, field in TEXTS.items()},
            **{key: _counts(raw.get(field)) for key, field in COUNTS.items()}}


def _at(match: re.Match) -> str:
    y, mo, d, h, mi, s = match.groups()
    return f"{y}-{mo}-{d}T{h}:{mi}:{s}"


class Insights:
    def __init__(self, folder: Path, costs: Costs) -> None:
        self.folder = folder        # ~/.claude/usage-data
        self.costs = costs          # session ids -> their whole token totals, from TokenUsage

    def reports(self) -> dict:
        """Dated reports, newest first. report.html is a copy of the newest one, so it is left out."""
        found = []
        if self.folder.is_dir():
            for path in self.folder.iterdir():
                match = REPORT.fullmatch(path.name)
                if match and path.is_file():
                    found.append({"file": path.name, "at": _at(match), "path": str(path),
                                  "bytes": path.stat().st_size})
        found.sort(key=lambda r: r["at"], reverse=True)
        return {"folder": str(self.folder), "reports": found}

    def report(self, file: str) -> dict:
        match = REPORT.fullmatch(file)
        known = {r["file"]: r for r in self.reports()["reports"]}
        if not match or file not in known:
            raise ApiError("That report isn't in Claude Code's insights folder.")
        path = self.folder / file
        if path.stat().st_size > MAX_REPORT_BYTES:
            raise ApiError("That report is too large to show here. Open it in your browser instead.")
        return {"file": file, "at": _at(match), "path": str(path),
                "html": path.read_text(encoding="utf-8", errors="replace")}

    def sessions(self) -> dict:
        """Every judged session by its id, and the names of files that could not be read."""
        judged: dict[str, dict] = {}
        unreadable: list[str] = []
        facets = self.folder / "facets"
        for path in sorted(facets.glob("*.json")) if facets.is_dir() else []:
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                unreadable.append(path.name)
                continue
            if not isinstance(raw, dict):
                unreadable.append(path.name)
                continue
            session = _text(raw.get("session_id")) or path.stem
            judged[session] = _kept(raw)
        return {"judged": judged, "unreadable": unreadable}

    def judged(self, session: str) -> dict | None:
        return self.sessions()["judged"].get(session)

    def outcomes(self) -> dict:
        """How the judged sessions went, what each outcome cost at API prices, and what went wrong most often."""
        read = self.sessions()
        judged = read["judged"]
        costs = self.costs(list(judged))
        groups: dict[str, dict] = {}
        friction: dict[str, int] = {}
        for session, facts in judged.items():
            group = groups.setdefault(facts["outcome"] or "unknown",
                                      {"sessions": 0, "costed": 0, "cost": 0.0, "tokens": 0})
            group["sessions"] += 1
            if session in costs:
                group["costed"] += 1
                group["cost"] += costs[session].get("cost", 0.0)
                group["tokens"] += costs[session].get("tokens", 0)
            for kind in facts["friction"]:
                friction[kind] = friction.get(kind, 0) + 1
        order = {o: i for i, o in enumerate(OUTCOMES)}
        rows = sorted(({"outcome": o, **g, "cost": round(g["cost"], 4)} for o, g in groups.items()),
                      key=lambda g: (order.get(g["outcome"], len(order)), g["outcome"]))
        missed = sum(g["cost"] for g in rows if g["outcome"] not in WORKED)
        newest = self.reports()["reports"]
        return {"judged": len(judged), "unreadable": read["unreadable"], "costed": len(costs),
                "worked": sum(g["sessions"] for g in rows if g["outcome"] in WORKED),
                "missed_cost": round(missed, 4), "groups": rows,
                "friction": [{"kind": k, "sessions": n} for k, n in sorted(friction.items(), key=lambda f: (-f[1], f[0]))],
                "report_at": newest[0]["at"] if newest else ""}
