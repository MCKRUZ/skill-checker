"""The spend governor read without changing it, the 5-hour window rule borrowed from developer-overwatch, and the
spend items on the Your setup page. Fake homes only."""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from skillcheck import spend_governor as g
from skillcheck.runner import remove_tree
from skillcheck.service import setup_spend as s

NOW = datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc)


class Window(unittest.TestCase):
    def test_a_window_chains_from_earlier_activity_not_from_the_last_five_hours(self):
        activity = [NOW - timedelta(hours=6), NOW - timedelta(hours=4.5), NOW - timedelta(hours=0.5)]
        self.assertEqual(g.current_window(activity, NOW), (NOW - timedelta(hours=0.5), NOW + timedelta(hours=4.5)))

    def test_no_window_is_open_after_a_long_gap_or_with_no_activity(self):
        self.assertIsNone(g.current_window([NOW - timedelta(hours=5)], NOW), "it reset exactly now")
        self.assertIsNone(g.current_window([], NOW))
        self.assertIsNone(g.current_window([NOW + timedelta(minutes=1)], NOW), "the future doesn't count")

    def test_the_last_weekly_reset_is_at_or_before_now(self):
        thursday_3pm = datetime(2026, 12, 17, 15, 0)
        self.assertEqual(g.last_week_reset(thursday_3pm, 3, 14), datetime(2026, 12, 17, 14, 0))
        self.assertEqual(g.last_week_reset(datetime(2026, 12, 17, 13, 0), 3, 14), datetime(2026, 12, 10, 14, 0))


class ReadGovernor(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp(prefix="skillcheck-governor-"))
        self.addCleanup(remove_tree, self.home)

    def test_not_installed(self):
        self.assertFalse(g.read(self.home)["installed"])

    def test_installed_limits_are_read_and_hooks_found_in_settings(self):
        folder = self.home / g.FOLDER
        folder.mkdir(parents=True)
        (folder / "config.json").write_text(json.dumps({"_about": "words", "five_hour_limit_usd": 670,
                                                        "weekly_limit_usd": 2680, "secret": "x"}), encoding="utf-8")
        (folder / "governor.json").write_text(json.dumps({"mode": "enforce", "soft": 60}), encoding="utf-8")
        found = g.read(self.home)
        self.assertEqual((found["installed"], found["hooks_on"]), (True, False))
        self.assertEqual(found["guard"], {"five_hour_limit_usd": 670, "weekly_limit_usd": 2680})
        (self.home / ".claude" / "settings.json").write_text(json.dumps({"hooks": {"PreToolUse": [{"hooks": [
            {"type": "command", "command": "python ~/.claude/hooks/spend-guard/spend_guard.py check"}]}]}}),
            encoding="utf-8")
        self.assertTrue(g.read(self.home)["hooks_on"])
        (self.home / ".claude" / "settings.json").write_text(json.dumps({"hooks": {"PreToolUse": [{"hooks": [
            {"type": "command", "command": "python", "args": ["~/.claude/hooks/spend-guard/spend_guard.py"]}]}]}}),
            encoding="utf-8")
        self.assertTrue(g.read(self.home)["hooks_on"], "a hook giving its arguments apart is found too")


class SpendItems(unittest.TestCase):
    def test_the_window_is_amber_at_three_quarters_and_red_at_the_limit(self):
        window = (NOW - timedelta(hours=1), NOW + timedelta(hours=4))
        self.assertEqual(s.five_hours(window, 100, 670, "estimate")["state"], s.GOOD)
        self.assertEqual(s.five_hours(window, 510, 670, "estimate")["state"], s.WARN)
        self.assertEqual(s.five_hours(window, 700, 670, "estimate")["state"], s.BAD)
        self.assertEqual(s.five_hours(None, 0, 670, "estimate")["value"], "No window open now")

    def test_the_week_turns_red_at_the_governors_brake(self):
        since = NOW - timedelta(days=2)
        self.assertEqual(s.week(2_300, since, 2_680, 0.85)["state"], s.BAD)
        self.assertEqual(s.week(None, None, None, None)["state"], s.UNKNOWN)

    def test_a_governor_on_says_its_brake_only_when_one_is_set(self):
        on = {"installed": True, "hooks_on": True, "governor": {"mode": "enforce"}}
        self.assertEqual(s.governor(on)["value"], "On, enforce mode")
        braked = {**on, "guard": {"weekly_brake_fraction": 0.85}}
        self.assertEqual(s.governor(braked)["value"], "On, enforce mode; brake at 85% of the week")

    def test_a_governor_without_its_hooks_warns(self):
        self.assertEqual(s.governor({"installed": True, "hooks_on": False})["state"], s.WARN)
        self.assertEqual(s.governor({"installed": False})["state"], s.UNKNOWN)


if __name__ == "__main__":
    unittest.main()
