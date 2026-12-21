"""Rules for the Your setup page's spend items: the spend governor's state, the current 5-hour window and the week,
against the limits the governor (or Settings) holds. Dollars are at API prices, an estimate of plan use."""
from __future__ import annotations

from datetime import datetime

from .setup_checks import BAD, GOOD, UNKNOWN, WARN, item

AMBER, RED = 0.75, 1.0          # developer-overwatch's budget colours


def governor(found: dict) -> dict:
    if not found.get("installed"):
        return item("governor", "spend", "Spend governor", UNKNOWN, "Not installed",
                    "claude-spend-governor stops long helper agents and brakes new costly launches near your limits.")
    on, gov = found.get("hooks_on"), found.get("governor", {})
    guard = found.get("guard", {})
    brake = guard.get("weekly_brake_fraction")
    braking = f"; brake at {round(brake * 100)}% of the week" if brake else ""
    value = f"On, {gov.get('mode', 'unknown')} mode{braking}" if on else "Installed, but its hooks are off"
    rows = [{"name": k, "value": v} for k, v in {**guard, **gov}.items()]
    return item("governor", "spend", "Spend governor", GOOD if on else WARN, value,
                "It checkpoints helper agents that run long and refuses new costly launches near your limits.",
                "Its hooks are missing from your settings: run its installer again.", rows=rows)


def _share_state(spent: float, limit: float | None, red: float = RED) -> str:
    if not limit:
        return GOOD
    return BAD if spent >= limit * red else WARN if spent >= limit * AMBER else GOOD


def five_hours(window: tuple[datetime, datetime] | None, spent: float, limit: float | None, source: str) -> dict:
    if window is None:
        return item("five_hours", "spend", "This 5-hour window", GOOD, "No window open now",
                    "Claude plans limit use per 5-hour window; one opens with your first message after the last ends.")
    start, reset = (t.astimezone() for t in window)
    share = f", {round(spent / limit * 100)}% of the ${limit:,.0f} {source}" if limit else ""
    return item("five_hours", "spend", "This 5-hour window", _share_state(spent, limit),
                f"${spent:,.2f} since {start:%H:%M}, resets about {reset:%H:%M}{share}",
                "An estimate: Anthropic's own window can't be seen, so it starts at your first reply after a gap.",
                "Slow down or switch heavy work to a cheaper model until the window resets.")


def week(spent: float | None, since: datetime | None, limit: float | None, brake: float | None) -> dict:
    if spent is None or since is None or not limit:
        return item("week", "spend", "This week", UNKNOWN, "No weekly limit set",
                    "Set one in the spend governor to see the week against it.")
    return item("week", "spend", "This week", _share_state(spent, limit, brake or RED),
                f"${spent:,.2f} since {since:%a %H:%M}, {round(spent / limit * 100)}% of about ${limit:,.0f}",
                "The weekly allowance is an estimate the governor was calibrated to; check it against the meter.",
                "Near the brake, the governor refuses new costly agent launches until you type spend-ok.")
