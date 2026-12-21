"""The rules behind the Your setup page: each turns numbers already measured into one item with a state (good, warn,
bad or unknown), a plain reason, what to do, and a safe fix where skillcheck has one. Nothing here reads files.

A number the logs never recorded makes an item "unknown", never "good"."""
from __future__ import annotations

from statistics import median

GOOD, WARN, BAD, UNKNOWN = "good", "warn", "bad", "unknown"
CHARS_PER_TOKEN = 4

START_TOKENS = (50_000, 100_000)            # context on a session's first reply
ALWAYS_LOADED = (8_000, 20_000)             # CLAUDE.md and rules that load in every session
HOOK_TEXT = (1_000, 3_000)                  # tokens hooks add to each message
SERVER_TEXT = (10_000, 25_000)              # tokens of tool-server instructions in every session
HOOK_MS = (500, 2_000)                      # average time one hook adds each time it runs
EVERY_TURN = {"PreToolUse", "PostToolUse", "PostToolUseFailure", "Stop", "UserPromptSubmit", "SubagentStop"}


def _state(value: float | None, limits: tuple[float, float]) -> str:
    if value is None:
        return UNKNOWN
    return BAD if value >= limits[1] else WARN if value >= limits[0] else GOOD


def _k(tokens: float) -> str:
    return f"{tokens / 1000:.1f}K" if tokens < 10_000 else f"{round(tokens / 1000)}K"


def item(key: str, group: str, title: str, state: str, value: str, why: str, todo: str = "", *,
         basis: str = "measured", link: str = "", fix: dict | None = None, rows: list | None = None) -> dict:
    return {"id": key, "group": group, "title": title, "state": state, "value": value, "why": why,
            "todo": todo if state in (WARN, BAD) else "", "basis": basis, "link": link, "fix": fix,
            "rows": rows or []}


# ---------------------------------------------------------------------------------------------- before you type
def start_size(sizes: list[int]) -> dict:
    """`sizes`: the context on the first reply of each recent session, in tokens."""
    mid = median(sizes) if sizes else None
    return item("start", "start", "What every session loads before you type", _state(mid, START_TOKENS),
                f"{_k(mid)} tokens (typical of {len(sizes)} recent sessions)" if mid is not None
                else "Not recorded yet",
                "Claude re-reads all of this on every reply. Most of it comes from cache at a tenth of the price, but "
                "it still fills the context and slows each reply.",
                "Look at the biggest parts below: the skill list, tool servers, rules files and hook text.")


def skill_list(summary: dict | None) -> dict:
    if not summary:
        return item("skill_list", "start", "Claude's skill list", UNKNOWN, "Not seen in the logs yet",
                    "Claude Code lists your skills in every session, with about 1% of the context for it.")
    cut, names = summary.get("cut", 0), summary.get("name_only", 0)
    state = BAD if names else WARN if cut else GOOD
    value = (f"{summary['skills']} skills: {summary['full']} in full, {cut} shortened, {names} name only")
    return item("skill_list", "start", "Claude's skill list", state, value,
                "When the list is full, Claude Code shortens descriptions, starting with the skills you use least. "
                "A shortened description makes Claude less likely to pick that skill.",
                "Turn off skills and plugins you don't use, on the Skills page, or turn off connectors that bring "
                "skills you don't need.", basis="estimate", link="/skills")


def always_loaded(rows: list[dict]) -> dict:
    """`rows`: the Memory page's files. Counted: yours and your organization's that load in every session."""
    loaded = [r for r in rows if r.get("scope") in ("managed", "user") and not r.get("off")
              and not (r.get("kind") == "rule" and r.get("paths"))]
    total = sum(r.get("tokens", 0) for r in loaded)
    biggest = sorted(loaded, key=lambda r: -r.get("tokens", 0))[:5]
    return item("always_loaded", "start", "Instructions every session reads", _state(total, ALWAYS_LOADED),
                f"About {_k(total)} tokens in {len(loaded)} file(s)",
                "Your CLAUDE.md and rules files load into every session in every project.",
                "Move rules that only matter for some files behind a paths: line, so they load only when needed, "
                "and trim the biggest files.", basis="estimate", link="/memory",
                rows=[{"name": r.get("name", ""), "file": r.get("file", ""), "tokens": r.get("tokens", 0)}
                      for r in biggest])


def hook_text(chars: int | None, turns: int | None) -> dict:
    per = chars / turns / CHARS_PER_TOKEN if chars is not None and turns else None
    return item("hook_text", "start", "Text hooks add to your messages", _state(per, HOOK_TEXT),
                f"About {_k(per)} tokens added {turns} time(s)" if per is not None else "None recorded",
                "Some hooks add text to what Claude reads, often on every message you send. It adds up quickly.",
                "Open the Hooks page and shorten or turn off the hooks that add the most.", basis="estimate",
                link="/hooks")


def server_text(info: dict[str, dict], denied: set[str]) -> dict:
    """`info`: each tool server's instruction size and, for a connector, its name, from the logs. Only a server with
    a name of its own is matched against `denied`: one without a name stays listed by its id."""
    rows = sorted(({"name": v.get("label") or k, "id": k, "tokens": round(v["chars"] / CHARS_PER_TOKEN)}
                   for k, v in info.items() if not v.get("label") or v["label"] not in denied),
                  key=lambda r: -r["tokens"])
    total = sum(r["tokens"] for r in rows)
    return item("server_text", "start", "Tool server instructions", _state(total if rows else None, SERVER_TEXT),
                f"About {_k(total)} tokens from {len(rows)} server(s)" if rows else "Not seen in the logs yet",
                "Each tool server and claude.ai connector can send instructions that load into every session, even "
                "when its tools wait until needed.",
                "Turn off the servers and connectors you don't use; the biggest are listed.", basis="estimate",
                link="/servers", rows=rows[:8])


# ---------------------------------------------------------------------------------------------- hooks
def slow_hooks(timed: list[dict], fixes: dict[tuple[str, str], dict]) -> dict:
    """`timed`: each hook's runs and time from the logs. `fixes`: (event, command) -> how to turn that hook off."""
    rows = []
    for h in timed:
        if not h.get("timed") or h["event"] not in EVERY_TURN:
            continue
        average = h["total_ms"] / h["timed"]
        if average >= HOOK_MS[0]:
            rows.append({"event": h["event"], "command": h["command"], "runs": h["runs"],
                         "average_ms": round(average), "total_s": round(h["total_ms"] / 1000),
                         "fix": fixes.get((h["event"], h["command"]))})
    rows.sort(key=lambda r: -r["total_s"])
    worst = max((r["average_ms"] for r in rows), default=None)
    state = GOOD if timed and not rows else _state(worst, HOOK_MS) if rows else UNKNOWN
    return item("slow_hooks", "hooks", "Hooks that slow every step", state,
                f"{len(rows)} slow hook(s), {sum(r['total_s'] for r in rows)} s in all" if rows
                else "No slow hooks" if timed else "No hook times recorded",
                "These hooks run on every tool call or every reply, so a second each adds minutes to a long session.",
                "Turn off the slow ones you can live without, or make them faster.", link="/hooks", rows=rows)
