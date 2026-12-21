"""Rules for the Your setup page's session and unused-parts items: which sessions wasted the most and why, and which
tool servers, connectors and plugins never earned their place. Nothing here reads files."""
from __future__ import annotations

from .setup_checks import BAD, GOOD, UNKNOWN, WARN, item

COMPACTIONS = 3
PEAK_TOKENS = 600_000
CACHE_SHARE = 0.7           # below this share of input from cache, on a session big enough to matter
CACHE_MIN_TOKENS = 1_000_000
TOOL_ERRORS = 20
BLOCKED = 5
AGENT_SHARE, AGENT_MIN_COST = 0.5, 5.0
UNUSED_DAYS = 90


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


def unused(key: str, title: str, parts: list[dict], why: str, todo: str, link: str) -> dict:
    """`parts`: each part with `name`, `last_used` ('' when never in the logs) and the `fix` that turns it off."""
    idle = sorted((p for p in parts if not p.get("recent")), key=lambda p: (p.get("last_used") or "", p["name"]))
    state = UNKNOWN if not parts else GOOD if not idle else WARN
    value = (f"{len(idle)} of {len(parts)} not used in {UNUSED_DAYS} days" if idle
             else f"All {len(parts)} used in {UNUSED_DAYS} days" if parts else "None found")
    return item(key, "unused", title, state, value, why, todo, link=link,
                rows=[{"name": p["name"], "last_used": p.get("last_used") or "", "fix": p.get("fix")} for p in idle])

