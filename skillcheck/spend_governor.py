"""claude-spend-governor, read only: whether its hooks are on and the limits it was set to. Its files are
~/.claude/hooks/spend-guard/config.json (the spend alarm, brake and the estimated plan limits) and governor.json (the
helper-agent checkpoint). skillcheck never changes them.

Also the 5-hour window rule, borrowed from developer-overwatch's UsageWindow: a window opens at the first activity
and lasts 5 hours; the first activity at or after its end opens the next. Anthropic's own boundaries can't be seen,
so this is an estimate."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from . import hook_risks

FOLDER = Path(".claude") / "hooks" / "spend-guard"
WINDOW = timedelta(hours=5)
MARKS = ("spend-guard", "spend_guard", "governor.py")
GUARD_KEYS = ("alert_at_usd", "five_hour_limit_usd", "daily_budget_usd", "weekly_limit_usd", "weekly_brake_fraction",
              "week_reset_weekday", "week_reset_hour")
GOVERNOR_KEYS = ("mode", "soft", "hard", "ctx_soft", "ctx_hard")


def _json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _hook_commands(settings: dict) -> list[str]:
    hooks = settings.get("hooks")
    found = []
    for groups in (hooks.values() if isinstance(hooks, dict) else []):
        for group in groups if isinstance(groups, list) else []:
            for hook in (group.get("hooks") or []) if isinstance(group, dict) else []:
                if isinstance(hook, dict) and isinstance(hook.get("command"), str):
                    found.append(hook_risks.command_line(hook))
    return found


def read(home: Path) -> dict:
    folder = home / FOLDER
    if not folder.is_dir():
        return {"installed": False, "hooks_on": False, "guard": {}, "governor": {}}
    commands = _hook_commands(_json(home / ".claude" / "settings.json"))
    guard, governor = _json(folder / "config.json"), _json(folder / "governor.json")
    return {"installed": True, "hooks_on": any(m in c for c in commands for m in MARKS),
            "guard": {k: guard[k] for k in GUARD_KEYS if isinstance(guard.get(k), (int, float))},
            "governor": {k: governor[k] for k in GOVERNOR_KEYS if isinstance(governor.get(k), (int, float, str))}}


def current_window(activity: list[datetime], now: datetime) -> tuple[datetime, datetime] | None:
    """The estimated window holding `now` (its start and reset), or None when none is open. `activity` must reach back
    past the last 5-hour gap (a day is plenty): windows chain from earlier ones."""
    start = None
    for t in sorted(a for a in activity if a <= now):
        if start is None or t >= start + WINDOW:
            start = t
    if start is None or now >= start + WINDOW:
        return None
    return start, start + WINDOW


def last_week_reset(now_local: datetime, weekday: int, hour: int) -> datetime:
    """The most recent weekly reset at `weekday` (Monday 0) and `hour`, local time, at or before now."""
    reset = (now_local - timedelta(days=(now_local.weekday() - weekday) % 7)).replace(hour=hour, minute=0, second=0,
                                                                                         microsecond=0)
    return reset if reset <= now_local else reset - timedelta(days=7)
