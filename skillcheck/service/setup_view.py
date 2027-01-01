"""The Your setup page: everything that makes Claude Code slower or costlier on this computer, gathered from what
skillcheck already reads (session logs, settings, the Memory, Hooks, Servers and Skills pages) and judged by the
rules in setup_checks and setup_waste. Reading only: fixes go through the existing switches, each with Undo."""
from __future__ import annotations

import threading
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .. import mcp_servers, spend_governor
from . import missing_tools as missing
from . import setup_checks as checks
from . import setup_spend as spend
from . import setup_waste as waste
from .connector_switch import PREFIX, ConnectorSwitch
from .session_facts import SessionFacts
from .store import Store
from .token_usage import _since

RECENT_DAYS = 14            # sessions whose start size counts toward "typical"
WINDOW_DAYS = 30
CONTEXT = "(input + cache_read + cache_5m + cache_1h)"
GROUPS = [("start", "Before you type"), ("hooks", "Hooks"), ("sessions", "Sessions"), ("done", "Did the job get done"),
          ("unused", "Parts that don't earn their place"), ("skills", "Skills"), ("spend", "Spend limits")]
# Every item the page can show, for the switches in Settings (reading the whole page to list them would be slow).
CHECKS = [("start", "What every session loads before you type"), ("skill_list", "Claude's skill list"),
          ("always_loaded", "Instructions every session reads"), ("hook_text", "Text hooks add to your messages"),
          ("server_text", "Tool server instructions"), ("slow_hooks", "Hooks that slow every step"),
          ("sessions", "Sessions that wasted the most"), ("done", "Did the job get done"),
          ("unused_connectors", "claude.ai connectors"), ("unused_servers", "Tool servers"),
          ("unused_plugins", "Plugins"), ("missing_tools", "Skills that name tools you don't have"),
          ("governor", "Spend governor"), ("five_hours", "This 5-hour window"),
          ("week", "This week")]


def _days_ago(at: str) -> float | None:
    when = _parse(at)
    return None if when is None else (datetime.now(timezone.utc) - when).days


class SetupView:
    def __init__(self, store: Store, facts: SessionFacts, connectors: ConnectorSwitch, user_home: Path,
                 sources: dict[str, Callable]) -> None:
        self.store = store
        self.facts = facts
        self.connectors = connectors
        self.home = user_home
        # page readers already in the service: memory, hooks, inventory, totals (session -> cost), outcomes, extra
        self.sources = sources
        self._own = threading.local()       # .inventory: the list this thread's view has read

    def view(self, off: list[str]) -> dict:
        """Every item, minus the ones switched off in Settings (listed, so the page can offer them back)."""
        self._own.inventory = None
        items = [self.start_size(), *self.fixed_costs(), self.slow_hooks(), *self.sessions(), *self.unused(),
                 self.missing_tools(), *self.spend(), *self.sources.get("extra", lambda: [])()]
        return {"groups": [{"id": g, "title": t} for g, t in GROUPS],
                "items": [i for i in items if i["id"] not in off],
                "switched_off": [{"id": i["id"], "title": i["title"]} for i in items if i["id"] in off],
                "read": self.facts.read_state()}

    def inventory(self) -> dict:
        """The Skills page's list, read once per view: it is the slowest source."""
        if getattr(self._own, "inventory", None) is None:
            self._own.inventory = self.sources["inventory"]()
        return self._own.inventory

    # ------------------------------------------------------------------ before you type
    def start_size(self) -> dict:
        rows = self.store.all(
            f"SELECT r.session, {CONTEXT} AS size FROM token_replies r JOIN (SELECT session, MIN(at) AS at FROM "
            "token_replies WHERE agent = 0 AND at >= ? GROUP BY session) f ON r.session = f.session AND r.at = f.at "
            "WHERE r.agent = 0", _since(RECENT_DAYS))
        return checks.start_size([r["size"] for r in rows])

    def fixed_costs(self) -> list[dict]:
        inventory = self.inventory()
        memory = self.sources["memory"]()
        text = self.store.one("SELECT SUM(a) AS chars, COUNT(*) AS turns FROM log_facts WHERE kind = 'hook_text' "
                              "AND at >= ?", _since(RECENT_DAYS)) or {}
        return [checks.skill_list(inventory.get("listing")), checks.always_loaded(memory.get("items", [])),
                checks.hook_text(text.get("chars"), text.get("turns")),
                checks.server_text(self._server_info(), self.connectors.denied())]

    def _server_info(self) -> dict[str, dict]:
        rows = self.store.all("SELECT name, a FROM log_facts WHERE kind = 'server_info' AND at >= ?",
                              _since(RECENT_DAYS))
        out = {}
        for r in rows:
            server, _, label = r["name"].partition("\t")
            out[server] = {"chars": r["a"], "label": PREFIX + label if label else ""}
        claims = Counter(v["label"] for v in out.values() if v["label"])
        return {k: {**v, "label": v["label"] if claims[v["label"]] == 1 else ""} for k, v in out.items()}

    # ------------------------------------------------------------------ hooks
    def slow_hooks(self) -> dict:
        fixes = {}
        for h in self.sources["hooks"]().get("hooks", []):
            if h.get("can_turn_off") and h.get("type") == "command":
                fixes[(h["event"], h["command"])] = {
                    "kind": "hook_off", "file": h["file"], "event": h["event"], "group": h["group"],
                    "index": h["index"], "version": h["version"], "label": "Turn this hook off"}
        return checks.slow_hooks(self.facts.hooks(WINDOW_DAYS), fixes)

    # ------------------------------------------------------------------ sessions
    def session_rows(self, days: int) -> list[dict]:
        tokens = {r["session"]: r for r in self.store.all(
            f"SELECT session, MAX(CASE WHEN agent = 0 THEN {CONTEXT} END) AS peak, "
            f"SUM({CONTEXT} + output) AS tokens, SUM(cache_read) AS cache_read, SUM({CONTEXT}) AS context, "
            f"SUM(CASE WHEN agent = 1 THEN {CONTEXT} + output ELSE 0 END) AS agent_tokens, MAX(at) AS at "
            "FROM token_replies GROUP BY session HAVING MAX(at) >= ?", _since(days))}
        facts = self.facts.per_session(3650)
        costs = self.sources["totals"](list(tokens))
        titles = {r["session"]: r for r in self.store.all("SELECT * FROM token_sessions")}
        outcomes: dict[str, dict] = self.sources.get("outcomes", lambda: {})()
        rows = []
        for session, t in tokens.items():
            f, title = facts.get(session, {}), titles.get(session, {})
            rows.append({**f, "session": session, "at": t["at"], "peak": t["peak"], "tokens": t["tokens"],
                         "cache_share": t["cache_read"] / t["context"] if t["context"] else None,
                         "agent_share": t["agent_tokens"] / t["tokens"] if t["tokens"] else None,
                         "cost": costs.get(session, {}).get("cost"), "project": title.get("project", ""),
                         "title": title.get("custom") or title.get("ai") or "",
                         "outcome": outcomes.get(session, {}).get("outcome", ""),
                         "friction": outcomes.get(session, {}).get("friction", ""),
                         "graded_by": outcomes.get(session, {}).get("by", "")})
        return rows

    def sessions(self) -> list[dict]:
        rows = self.session_rows(WINDOW_DAYS)
        grading = self.sources.get("grading", lambda: None)()
        return [waste.sessions(rows, WINDOW_DAYS), waste.done(rows, WINDOW_DAYS, grading)]

    # ------------------------------------------------------------------ unused parts
    def unused(self) -> list[dict]:
        calls = self.facts.servers()
        history = self._history_days()
        why = (f"Records start {history} days ago, so 'not used' means not in that time."
               if history < waste.UNUSED_DAYS else "")
        return [self._unused_connectors(calls, why), self._unused_servers(calls, why),
                self._unused_plugins(calls, why)]

    def _history_days(self) -> int:
        row = self.store.one("SELECT MIN(at) AS first FROM token_replies")
        first = _days_ago(row["first"]) if row and row["first"] else None
        return int(first) if first is not None else 0

    @staticmethod
    def _recent(last_at: str | None) -> bool:
        ago = _days_ago(last_at) if last_at else None
        return ago is not None and ago <= waste.UNUSED_DAYS

    def _unused_connectors(self, calls: dict, why: str) -> dict:
        labels = {v["label"]: server for server, v in self._server_info().items() if v["label"]}
        denied = self.connectors.denied()
        parts = []
        for name in self.connectors.names():
            if name in denied:
                continue
            last = calls.get(labels.get(name, ""), {}).get("last_at", "")
            parts.append({"name": name, "last_used": last, "recent": self._recent(last),
                          "fix": {"kind": "connector_off", "name": name, "label": "Turn off in Claude Code"}})
        return waste.unused("unused_connectors", "claude.ai connectors", parts,
                            ("Each connector loads its instructions and, often, skills into every session. "
                             + why).strip(),
                            "Turn off the ones you don't use. They stay in your claude.ai account.", "/servers")

    def _unused_servers(self, calls: dict, why: str) -> dict:
        parts = []
        for s in mcp_servers.inventory(self.home).servers:
            if s.scope == "plugin":
                continue        # a plugin's server goes with its plugin
            last = calls.get(s.name.replace(":", "_"), {}).get("last_at", "")
            parts.append({"name": s.name, "last_used": last, "recent": self._recent(last),
                          "fix": {"kind": "server_off", "key": s.key, "label": "Turn off everywhere"}})
        return waste.unused("unused_servers", "Tool servers", parts,
                            ("A tool server starts with every session and lists its tools. " + why).strip(),
                            "Turn off the ones you don't use.", "/servers")

    def _unused_plugins(self, calls: dict, why: str) -> dict:
        plugins: dict[str, dict] = {}
        for s in self.inventory().get("skills", []):
            if s.get("via") != "plugin" or not s.get("plugin") or s.get("plugin_on") is False:
                continue
            p = plugins.setdefault(s["plugin"], {"name": s["plugin"], "last_used": "", "skills": 0})
            p["skills"] += 1
            last = (s.get("usage") or {}).get("last_used") or ""
            p["last_used"] = max(p["last_used"], last)
        for pid, p in plugins.items():
            short = pid.partition("@")[0]
            for server, c in calls.items():
                if server.startswith(f"plugin_{short}_"):
                    p["last_used"] = max(p["last_used"], c["last_at"])
            p.update(recent=self._recent(p["last_used"]),
                     fix={"kind": "plugin_off", "id": pid, "label": "Turn off everywhere"})
        return waste.unused("unused_plugins", "Plugins", list(plugins.values()),
                            ("A plugin's skills sit in Claude's skill list in every session. " + why).strip(),
                            "Turn off plugins whose skills you never use.", "/plugins")

    # ------------------------------------------------------------------ skills
    def missing_tools(self) -> dict:
        known = self.sources.get("known_tools", lambda: None)()
        return missing.setup_item(known, self.inventory().get("skills", []) if known else [])

    # ------------------------------------------------------------------ spend limits
    def spend(self, now: datetime | None = None) -> list[dict]:
        now = now or datetime.now(timezone.utc)
        found = spend_governor.read(self.home)
        guard = found["guard"]
        times = [_parse(r["at"]) for r in self.store.all("SELECT DISTINCT at FROM token_replies WHERE at >= ?",
                                                         _since(1))]
        window = spend_governor.current_window([t for t in times if t], now)
        cost_since = self.sources["cost_since"]
        spent = cost_since(_log_time(window[0])) if window else 0.0
        limit, source = guard.get("five_hour_limit_usd"), "governor's estimate"
        if not limit:
            limit, source = self.sources["budget"]() or None, "budget"
        week_spent = since = None
        if guard.get("weekly_limit_usd") and "week_reset_weekday" in guard and "week_reset_hour" in guard:
            since = spend_governor.last_week_reset(now.astimezone(), int(guard["week_reset_weekday"]),
                                                   int(guard["week_reset_hour"]))
            week_spent = cost_since(_log_time(since))
        return [spend.governor(found), spend.five_hours(window, spent, limit, source),
                spend.week(week_spent, since, guard.get("weekly_limit_usd"), guard.get("weekly_brake_fraction"))]


def _parse(at: str) -> datetime | None:
    try:
        when = datetime.fromisoformat(at.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _log_time(when: datetime) -> str:
    """A moment in the logs' own UTC form, so it compares as text with what they record."""
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
