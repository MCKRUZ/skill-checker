"""Rules for the Your setup page's session and unused-parts items: which sessions wasted the most and why, and which
tool servers, connectors and plugins never earned their place. Nothing here reads files."""
from __future__ import annotations

from .insights import OUTCOMES, WORKED
from .setup_checks import BAD, GOOD, UNKNOWN, WARN, item

COMPACTIONS = 3
PEAK_TOKENS = 600_000
CACHE_SHARE = 0.7           # below this share of input from cache, on a session big enough to matter
CACHE_MIN_TOKENS = 1_000_000
TOOL_ERRORS = 20
BLOCKED = 5
AGENT_SHARE, AGENT_MIN_COST = 0.5, 5.0
UNUSED_DAYS = 90
DONE_SHARE = (0.8, 0.6)     # share of graded sessions fully or mostly done: good at or above, then fair


def flags(s: dict) -> list[str]:
    """Why one session wasted tokens or time, in plain words; empty when nothing stands out."""
    out = []
    n = s.get("compactions") or 0
    if n >= COMPACTIONS:
        minutes = f", {round(s['compact_ms'] / 60000)} min spent squeezing" if s.get("compact_ms") else ""
        out.append(f"Squeezed down {n} times{minutes}: start a fresh session when the task changes")
    if (s.get("peak") or 0) >= PEAK_TOKENS:
        out.append(f"Context reached {round(s['peak'] / 1000)}K tokens: each reply got slower and costlier")
    share = s.get("cache_share")
    if share is not None and share < CACHE_SHARE and (s.get("tokens") or 0) >= CACHE_MIN_TOKENS:
        out.append(f"Only {round(share * 100)}% of input came from cache: something kept changing the prompt's start")
    if (s.get("tool_errors") or 0) >= TOOL_ERRORS:
        out.append(f"{s['tool_errors']} tool calls failed and had to be retried")
    if (s.get("blocked") or 0) >= BLOCKED:
        out.append(f"{s['blocked']} tool calls were blocked: allow the safe ones in Permissions")
    agents = s.get("agent_share")
    if agents is not None and agents >= AGENT_SHARE and (s.get("cost") or 0) >= AGENT_MIN_COST:
        out.append(f"Side agents spent {round(agents * 100)}% of it")
    return out


def sessions(rows: list[dict], days: int) -> dict:
    """`rows`: each recent session's totals. The costliest flagged sessions are listed, worst first."""
    if not rows:
        return item("sessions", "sessions", "Sessions that wasted the most", UNKNOWN, "No sessions read yet",
                    "Read the logs on the Usage page first.", link="/usage")
    flagged = [{**r, "flags": flags(r)} for r in rows]
    flagged = [r for r in flagged if r["flags"]]
    total = sum(r.get("cost") or 0 for r in rows)
    wasted = sum(r.get("cost") or 0 for r in flagged)
    share = wasted / total if total else 0
    state = GOOD if not flagged else BAD if share >= 0.5 else WARN
    shown = sorted(flagged, key=lambda r: -(r.get("cost") or 0))[:12]
    return item("sessions", "sessions", "Sessions that wasted the most", state,
                f"{len(flagged)} of {len(rows)} sessions in {days} days, ${wasted:,.2f} of ${total:,.2f}"
                if flagged else f"Nothing stood out in {len(rows)} sessions",
                "Costs are at API prices. A flagged session isn't wrong, but the reason shows what would have made it "
                "cheaper or faster.",
                "Open the costliest one and look at its reasons first.", link="/usage",
                rows=[{k: r.get(k) for k in ("session", "title", "project", "at", "cost", "peak", "compactions",
                                             "tool_errors", "blocked", "outcome", "flags")} for r in shown])


def done(rows: list[dict], days: int, grading: dict | None) -> dict:
    """`rows`: recent sessions with their grade, if any. `grading`: what a press of Grade would do (None: unknown)."""
    graded = [r for r in rows if r.get("outcome") in OUTCOMES]
    missed = [r for r in graded if r["outcome"] not in WORKED]
    share = 1 - len(missed) / len(graded) if graded else None
    state = UNKNOWN if share is None else GOOD if share >= DONE_SHARE[0] else WARN if share >= DONE_SHARE[1] else BAD
    value = (f"{len(graded) - len(missed)} of {len(graded)} graded sessions got the job done"
             f"{f', {len(rows) - len(graded)} not graded' if len(rows) > len(graded) else ''}"
             if graded else f"None of {len(rows)} sessions in {days} days graded yet")
    lost = sum(r.get("cost") or 0 for r in missed)
    result = item("done", "done", "Did the job get done", state, value,
                  "Grades come free from /insights in Claude Code; sessions it hasn't judged can be graded here, by "
                  "Claude, when grading is switched on in Settings." + (f" Sessions that fell short cost ${lost:,.2f}."
                                                                        if missed else ""),
                  "Open the sessions that fell short: the friction says what got in the way most.",
                  basis="graded", link="/usage",
                  rows=[{k: r.get(k) for k in ("session", "title", "at", "cost", "outcome", "friction", "graded_by")}
                        for r in sorted(missed, key=lambda r: -(r.get("cost") or 0))[:12]])
    return {**result, "grading": grading}


def unused(key: str, title: str, parts: list[dict], why: str, todo: str, link: str) -> dict:
    """`parts`: each part with `name`, `last_used` ('' when never in the logs) and the `fix` that turns it off."""
    idle = sorted((p for p in parts if not p.get("recent")), key=lambda p: (p.get("last_used") or "", p["name"]))
    state = UNKNOWN if not parts else GOOD if not idle else WARN
    value = (f"{len(idle)} of {len(parts)} not used in {UNUSED_DAYS} days" if idle
             else f"All {len(parts)} used in {UNUSED_DAYS} days" if parts else "None found")
    return item(key, "unused", title, state, value, why, todo, link=link,
                rows=[{"name": p["name"], "last_used": p.get("last_used") or "", "fix": p.get("fix")} for p in idle])

