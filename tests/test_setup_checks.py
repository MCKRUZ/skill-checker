"""The Your setup page's rules: each number gets a state, a plain reason and, when it matters, what to do. A number the
logs never recorded is unknown, never good."""
from __future__ import annotations

import unittest

from skillcheck.service import setup_checks as c
from skillcheck.service import setup_waste as w


class BeforeYouType(unittest.TestCase):
    def test_the_typical_start_size_sets_the_state_and_nothing_measured_is_unknown(self):
        self.assertEqual(c.start_size([30_000, 40_000, 200_000])["state"], c.GOOD, "the typical size, not the worst")
        self.assertEqual(c.start_size([60_000, 70_000])["state"], c.WARN)
        self.assertEqual(c.start_size([150_000])["state"], c.BAD)
        empty = c.start_size([])
        self.assertEqual((empty["state"], empty["todo"]), (c.UNKNOWN, ""))

    def test_a_shortened_skill_list_warns_and_names_only_is_bad(self):
        base = {"skills": 152, "full": 57, "cut": 95, "name_only": 0}
        self.assertEqual(c.skill_list(base)["state"], c.WARN)
        self.assertEqual(c.skill_list({**base, "name_only": 3})["state"], c.BAD)
        self.assertEqual(c.skill_list({**base, "cut": 0})["state"], c.GOOD)
        self.assertEqual(c.skill_list(None)["state"], c.UNKNOWN)

    def test_only_files_that_load_everywhere_count_toward_always_loaded(self):
        rows = [{"scope": "user", "kind": "memory", "tokens": 6_000, "name": "CLAUDE.md"},
                {"scope": "user", "kind": "rule", "tokens": 3_000, "name": "style.md"},
                {"scope": "user", "kind": "rule", "tokens": 50_000, "paths": ["*.py"], "name": "py.md"},
                {"scope": "project", "kind": "memory", "tokens": 50_000, "name": "CLAUDE.md"},
                {"scope": "user", "kind": "rule", "tokens": 50_000, "off": "excluded", "name": "old.md"}]
        got = c.always_loaded(rows)
        self.assertEqual(got["state"], c.WARN)
        self.assertIn("9.0K", got["value"])
        self.assertEqual([r["name"] for r in got["rows"]], ["CLAUDE.md", "style.md"])

    def test_hook_text_is_judged_per_message(self):
        self.assertEqual(c.hook_text(4 * 2_000 * 10, 10)["state"], c.WARN)
        self.assertEqual(c.hook_text(0, 0)["state"], c.UNKNOWN)

    def test_turned_off_connectors_are_left_out_of_server_text(self):
        info = {"uuid-1": {"chars": 120_000, "label": "claude.ai Floot"}, "donsetch": {"chars": 400, "label": ""}}
        got = c.server_text(info, denied={"claude.ai Floot"})
        self.assertEqual((got["state"], [r["name"] for r in got["rows"]]), (c.GOOD, ["donsetch"]))
        self.assertEqual(c.server_text(info, denied=set())["state"], c.BAD)


class Hooks(unittest.TestCase):
    def test_only_hooks_that_run_every_step_and_are_slow_are_listed_with_their_fix(self):
        fix = {"kind": "hook_off", "file": "f", "event": "Stop", "group": 0, "index": 1, "version": "v"}
        timed = [{"event": "Stop", "command": "slow.ps1", "runs": 300, "timed": 300, "total_ms": 300_000},
                 {"event": "SessionStart", "command": "once", "runs": 5, "timed": 5, "total_ms": 50_000},
                 {"event": "PostToolUse", "command": "quick", "runs": 900, "timed": 900, "total_ms": 9_000},
                 {"event": "Stop", "command": "command hook 4", "runs": 300, "timed": 0, "total_ms": None}]
        got = c.slow_hooks(timed, {("Stop", "slow.ps1"): fix})
        self.assertEqual([(r["command"], r["average_ms"], r["fix"]) for r in got["rows"]], [("slow.ps1", 1000, fix)])
        self.assertEqual(got["state"], c.WARN)
        self.assertEqual(c.slow_hooks([], {})["state"], c.UNKNOWN)


class Sessions(unittest.TestCase):
    def test_each_kind_of_waste_gets_its_own_plain_reason(self):
        s = {"compactions": 50, "compact_ms": 600_000, "peak": 781_222, "cache_share": 0.4, "tokens": 5_000_000,
             "tool_errors": 170, "blocked": 6, "agent_share": 0.6, "cost": 120.0}
        found = w.flags(s)
        self.assertEqual(len(found), 6)
        self.assertTrue(found[0].startswith("Squeezed down 50 times, 10 min"))
        self.assertEqual(w.flags({"compactions": 1, "peak": 10_000, "cost": 1.0}), [])

    def test_not_recorded_numbers_never_raise_a_flag(self):
        self.assertEqual(w.flags({"compactions": None, "blocked": None, "cache_share": None, "agent_share": None}), [])

    def test_the_page_lists_the_costliest_flagged_sessions_and_judges_by_share_of_spend(self):
        rows = [{"session": "a", "cost": 90.0, "compactions": 9}, {"session": "b", "cost": 10.0}]
        got = w.sessions(rows, 30)
        self.assertEqual((got["state"], [r["session"] for r in got["rows"]]), (c.BAD, ["a"]))
        self.assertEqual(w.sessions([], 30)["state"], c.UNKNOWN)


class Unused(unittest.TestCase):
    def test_idle_parts_are_listed_oldest_first_with_their_fix(self):
        parts = [{"name": "floot", "recent": False, "last_used": "", "fix": {"kind": "connector_off"}},
                 {"name": "donsetch", "recent": True, "last_used": "2026-12-19"},
                 {"name": "canva", "recent": False, "last_used": "2026-08-01"}]
        got = w.unused("connectors", "Connectors", parts, "why", "todo", "/servers")
        self.assertEqual([r["name"] for r in got["rows"]], ["floot", "canva"])
        self.assertEqual(got["state"], c.WARN)


if __name__ == "__main__":
    unittest.main()
