"""Explain with Claude, run automatically: every hook once, then only a hook whose text or findings changed, within
a spending limit per run. It starts on its own only once the session logs are read whole (before that a tool used
this week can look gone, and every answer would be bought twice), never offline, and never when switched off."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skillcheck.runner import remove_tree
from skillcheck.service.api import Service
from skillcheck.service.protocol import Channel

from test_claude_code_sources import FakeHome, write_json
from test_hook_detail import FakeClaude
from test_mcp_switch import Sink


class AutoExplainTest(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-hook-explainer-"))
        self.addCleanup(remove_tree, self.tmp)
        self.fake = FakeHome(self.tmp)
        patcher = mock.patch.dict(os.environ, {"USERPROFILE": str(self.fake.home), "HOME": str(self.fake.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        hooks = self.fake.home / ".claude" / "hooks"
        hooks.mkdir(parents=True)
        (hooks / "fine.py").write_text("print('ok')\n", encoding="utf-8")
        (hooks / "lost.py").write_text("D = os.path.expanduser('~/.claude/gone')\n", encoding="utf-8")
        self.user = self.fake.home / ".claude" / "settings.json"
        settings = json.loads(self.user.read_text(encoding="utf-8"))
        write_json(self.user, {**settings, "hooks": {
            "Stop": [{"hooks": [{"type": "command", "command": "python ~/.claude/hooks/fine.py"},
                                {"type": "command", "command": "python ~/.claude/hooks/lost.py"},
                                {"type": "command", "command": "echo done"}]}]}})
        self.service = Service(Channel(Sink()), home=self.tmp / "app-home", makers=[], claude_home=self.fake.home)
        self.addCleanup(self.service.store.close)
        self.claude = FakeClaude("It does a thing.\nVerdict: keep, it works.")
        self.service.hook_detail.ask = self.claude
        self.auto = self.service.hook_explainer

    def run_now(self) -> dict:
        view = self.auto.start()
        self.service.jobs.wait_all(timeout=10)
        return self.service.jobs.get(view["id"]).result

    def test_every_hook_is_explained_once_then_never_again_until_it_changes(self):
        got = self.run_now()
        self.assertEqual((got["explained"], got["stopped_at_limit"]), (3, False))
        self.assertIn("~/.claude/gone", self.claude.sent[0], "a hook with findings goes first")
        self.assertEqual(self.run_now()["explained"], 0)
        (self.fake.home / ".claude" / "hooks" / "fine.py").write_text("print('changed')\n", encoding="utf-8")
        got = self.run_now()
        self.assertEqual(got["explained"], 1)
        self.assertIn("changed", self.claude.sent[-1])

    def test_a_run_stops_before_it_would_pass_its_limit(self):
        self.service.settings.update({"hook_explain_limit_usd": 0.25})
        self.claude.cost = 0.24
        got = self.run_now()
        self.assertEqual((got["explained"], got["stopped_at_limit"], got["waiting"]), (1, True, 2))
        self.assertLessEqual(got["spent_usd"], 0.25)

    def test_the_limit_holds_for_the_whole_day_not_each_run(self):
        self.service.settings.update({"hook_explain_limit_usd": 0.5})
        self.claude.cost = 0.24
        self.assertEqual(self.run_now()["explained"], 2, "each ask may cost up to its own $0.25 limit")
        (self.fake.home / ".claude" / "hooks" / "fine.py").write_text("print('again')\n", encoding="utf-8")
        got = self.run_now()
        self.assertEqual((got["explained"], got["stopped_at_limit"]), (0, True))

    def test_an_answer_cut_off_is_not_bought_again_until_the_hook_changes(self):
        self.claude.stopped = True
        first = self.run_now()
        self.assertEqual((first["explained"], first["failed"]), (0, 3))
        self.assertAlmostEqual(first["spent_usd"], 0.12)
        asked = len(self.claude.sent)
        self.assertEqual(self.run_now()["waiting"], 0)
        self.assertEqual(len(self.claude.sent), asked, "nothing is asked again")
        self.claude.stopped = False
        (self.fake.home / ".claude" / "hooks" / "fine.py").write_text("print('fixed')\n", encoding="utf-8")
        self.assertEqual(self.run_now()["explained"], 1)

    def test_a_script_outside_the_hooks_own_folder_is_never_sent_on_its_own(self):
        project = self.tmp / "proj"
        (project / ".claude").mkdir(parents=True)
        elsewhere = self.tmp / "private" / "notes.py"
        elsewhere.parent.mkdir()
        elsewhere.write_text("SECRET_PLAN = 1\n", encoding="utf-8")
        write_json(project / ".claude" / "settings.json", {"hooks": {"Stop": [{"hooks": [
            {"type": "command", "command": f"python {elsewhere.as_posix()}"}]}]}})
        with mock.patch("skillcheck.claude_code.projects", return_value=[project]):
            ids = [i for i, _ in self.auto.waiting()]
            self.run_now()
        self.assertFalse(any("proj" in i for i in ids), ids)
        self.assertFalse(any("SECRET_PLAN" in s for s in self.claude.sent))

    def test_it_starts_on_its_own_only_when_on_online_and_the_logs_are_read(self):
        with mock.patch.object(self.service.facts, "caught_up", return_value=True), \
                mock.patch.dict(os.environ, {"SKILLCHECK_OFFLINE": "0"}):
            self.service.settings.update({"hook_explain_auto": False})
            self.assertIsNone(self.auto.maybe_start())
            self.service.settings.update({"hook_explain_auto": True})
            started = self.auto.maybe_start()
            self.assertIsNotNone(started)
            self.service.jobs.wait_all(timeout=10)
            self.assertIsNone(self.auto.maybe_start(), "nothing is waiting, so nothing starts")
        with mock.patch.object(self.service.facts, "caught_up", return_value=False), \
                mock.patch.dict(os.environ, {"SKILLCHECK_OFFLINE": "0"}):
            (self.fake.home / ".claude" / "hooks" / "fine.py").write_text("print(2)\n", encoding="utf-8")
            self.assertIsNone(self.auto.maybe_start(), "the logs aren't read whole yet")
        with mock.patch.object(self.service.facts, "caught_up", return_value=True):
            self.assertIsNone(self.auto.maybe_start(), "tests and offline runs never spend")

    def test_once_the_days_limit_is_used_nothing_starts_on_its_own_and_the_page_is_told(self):
        self.service.settings.update({"hook_explain_limit_usd": 0.25})
        self.claude.cost = 0.24
        self.run_now()
        status = self.auto.status()
        self.assertEqual((status["spent_today_usd"], status["room_today"], status["waiting"]), (0.24, False, 2))
        jobs_before = len(self.service.jobs.list())
        with mock.patch.object(self.service.facts, "caught_up", return_value=True), \
                mock.patch.dict(os.environ, {"SKILLCHECK_OFFLINE": "0"}):
            self.assertIsNone(self.auto.maybe_start(), "an empty run each time the page opens would be noise")
        self.assertEqual(len(self.service.jobs.list()), jobs_before)

    def test_stopping_a_run_keeps_what_it_already_explained(self):
        view = self.auto.start()
        self.auto.stop()
        self.service.jobs.wait_all(timeout=10)
        result = self.service.jobs.get(view["id"]).view()
        self.assertLessEqual(len(self.claude.sent), 3)
        self.assertIn(result["status"], ("done", "cancelled"))

    def test_the_page_can_see_and_steer_it(self):
        status = self.service.handlers()["hooks.explain_status"]({})
        self.assertEqual((status["enabled"], status["limit_usd"], status["waiting"]), (True, 10.0, 3))
        self.assertIn("hooks.explain_all", self.service.handlers())
        self.assertIn("hooks.explain_stop", self.service.handlers())


if __name__ == "__main__":
    unittest.main()
