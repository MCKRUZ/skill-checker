"""One hook's side panel: its whole opening note, what its code suggests, how often its moment came, its history, and
Claude's explanation, which is paid for and so asked only when the user presses Explain. Claude here is a stand-in;
nothing is sent anywhere. Reads and writes a temp folder only."""
from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from skillcheck.runner import remove_tree
from skillcheck.service import hook_detail
from skillcheck.service.api import Service
from skillcheck.service.protocol import ApiError, Channel
from skillcheck.service.second_look import Reply

from test_claude_code_sources import FakeHome, write_json
from test_mcp_switch import Sink

TOKEN = "ghp_" + "d" * 36
GUARD = (f'"""Stops force pushes.\n\nReads the command Claude is about to run. Key: {TOKEN}\n"""\n'
         "import sys, json\nif 'push --force' in sys.stdin.read():\n    sys.exit(2)\n")


class FakeClaude:
    def __init__(self, answer: str = "It stops force pushes.", stopped: bool = False) -> None:
        self.sent: list[str] = []
        self.answer, self.stopped, self.cost = answer, stopped, 0.04

    def __call__(self, text: str, cancel: threading.Event | None = None, model: str = "") -> Reply:
        self.sent.append(text)
        return Reply(self.answer, self.cost, self.stopped)


class HookDetailTest(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-hook-detail-"))
        self.addCleanup(remove_tree, self.tmp)
        self.fake = FakeHome(self.tmp)
        patcher = mock.patch.dict(os.environ, {"USERPROFILE": str(self.fake.home), "HOME": str(self.fake.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.script = self.fake.home / ".claude" / "hooks" / "guard" / "guard.py"
        self.script.parent.mkdir(parents=True)
        self.script.write_text(GUARD, encoding="utf-8")
        self.user = self.fake.home / ".claude" / "settings.json"
        settings = json.loads(self.user.read_text(encoding="utf-8"))
        write_json(self.user, {**settings, "hooks": {
            "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command",
                                                          "command": "python ~/.claude/hooks/guard/guard.py"}]}],
            "Stop": [{"hooks": [{"type": "command", "command": "echo done"}]}]}})
        self.service = Service(Channel(Sink()), home=self.tmp / "app-home", makers=[], claude_home=self.fake.home)
        self.addCleanup(self.service.store.close)
        self.claude = FakeClaude()
        self.service.hook_detail.ask = self.claude
        self.guard = f"{self.user}#PreToolUse#0#0"

    def test_the_panel_shows_the_whole_note_masked_and_what_the_code_suggests(self):
        got = self.service.hook_detail.detail(self.guard)
        self.assertTrue(got["note"].startswith("Stops force pushes.\n\nReads the command"))
        self.assertNotIn(TOKEN, json.dumps(got))
        self.assertIn("blocks", [t["code"] for t in got["traits"]])
        self.assertEqual((got["scan"]["read"], got["scan"]["cut"]), (True, False))
        self.assertIsNone(got["history"]["git"], "a home folder outside git has file dates only")
        self.assertIn("happened", got["moment"])
        self.assertIsNone(got["explanation"])
        self.assertTrue(got["can_explain"])

    def test_a_hook_that_is_gone_says_so(self):
        with self.assertRaises(ApiError):
            self.service.hook_detail.detail(f"{self.user}#PreToolUse#4#0")

    def test_explaining_sends_the_masked_script_and_keeps_the_answer_and_its_cost(self):
        got = self.service.hook_detail.explain_now(self.guard, "claude-opus-5-5")
        [sent] = self.claude.sent
        self.assertNotIn(TOKEN, sent)
        self.assertIn("sys.exit(2)", sent)
        self.assertIn("python ~/.claude/hooks/guard/guard.py", sent)
        self.assertEqual((got["text"], got["cost_usd"]), ("It stops force pushes.", 0.04))
        shown = self.service.hook_detail.detail(self.guard)["explanation"]
        self.assertEqual((shown["text"], shown["cost_usd"]), ("It stops force pushes.", 0.04))

    def test_claude_is_asked_for_a_plain_answer_that_ends_in_a_verdict(self):
        self.service.hook_detail.explain_now(self.guard, "claude-opus-5-5")
        [sent] = self.claude.sent
        question = sent.split("<hook>")[0].lower()
        for asked in ("everyday comparison", "worth knowing", "verdict", "plain text", "no code"):
            self.assertIn(asked, question)

    def test_formatting_marks_are_dropped_because_the_panel_shows_text_as_it_is(self):
        self.claude.answer = "## In short\n**What it does:** stops `git push --force`.\n__Verdict:__ keep it."
        got = self.service.hook_detail.explain_now(self.guard, "claude-opus-5-5")
        self.assertEqual(got["text"], "In short\nWhat it does: stops git push --force.\nVerdict: keep it.")

    def test_the_command_and_a_url_are_masked_before_they_are_sent(self):
        settings = json.loads(self.user.read_text(encoding="utf-8"))
        settings["hooks"]["Stop"] = [{"hooks": [
            {"type": "command", "command": "export API_KEY=abc.def-ghi_jkl.mno && notify"},
            {"type": "http", "url": "https://hooks.example.test/in?token=abcdef123456"}]}]
        write_json(self.user, settings)
        self.service.hook_detail.explain_now(f"{self.user}#Stop#0#0", "claude-opus-5-5")
        self.service.hook_detail.explain_now(f"{self.user}#Stop#0#1", "claude-opus-5-5")
        sent = "\n".join(self.claude.sent)
        self.assertNotIn("abc.def-ghi_jkl.mno", sent)
        self.assertNotIn("abcdef123456", sent)

    def test_an_answer_about_an_older_script_is_not_shown_for_the_new_one(self):
        self.service.hook_detail.explain_now(self.guard, "claude-opus-5-5")
        self.script.write_text(GUARD + "print('changed')\n", encoding="utf-8")
        self.assertIsNone(self.service.hook_detail.detail(self.guard)["explanation"])

    def test_a_script_too_big_to_send_whole_is_never_sent_in_part(self):
        self.script.write_text(GUARD + "x = 1\n" * (hook_detail.EXPLAIN_BYTES // 6 + 10), encoding="utf-8")
        got = self.service.hook_detail.detail(self.guard)
        self.assertFalse(got["can_explain"])
        self.assertTrue(got["why_not"])
        with self.assertRaises(ApiError):
            self.service.hook_detail.explain_now(self.guard, "claude-opus-5-5")
        self.assertEqual(self.claude.sent, [])

    def test_an_answer_cut_by_claudes_safety_filter_is_not_kept(self):
        self.service.hook_detail.ask = FakeClaude(stopped=True)
        with self.assertRaises(ApiError):
            self.service.hook_detail.explain_now(self.guard, "claude-opus-5-5")
        self.assertIsNone(self.service.hook_detail.detail(self.guard)["explanation"])

    def test_a_hook_with_no_script_is_explained_from_its_command(self):
        got = self.service.hook_detail.detail(f"{self.user}#Stop#0#0")
        self.assertEqual((got["note"], got["scan"]["read"], got["can_explain"]), ("", False, True))
        self.assertTrue(got["moment"]["happened"] is not None, "after-answer moments are counted")

    def test_the_page_can_ask_for_both(self):
        detail = self.service.handlers()["hooks.detail"]({"id": self.guard})
        self.assertEqual(detail["id"], self.guard)
        self.assertIn("hooks.explain", self.service.handlers())

    def test_what_skillcheck_found_on_this_pc_is_shown_and_sent(self):
        self.script.write_text(GUARD + "NOTES = os.path.expanduser('~/.claude/gone-notes')\n", encoding="utf-8")
        found = self.service.hook_detail.detail(self.guard)["found"]
        self.assertEqual([f["code"] for f in found], ["missing_path"])
        self.service.hook_detail.explain_now(self.guard, "claude-opus-5-5")
        [sent] = self.claude.sent
        self.assertIn("<found>", sent)
        self.assertIn("~/.claude/gone-notes", sent.split("<found>")[1])

    def test_an_answer_is_asked_again_when_what_was_found_changes(self):
        self.script.write_text(GUARD + "NOTES = os.path.expanduser('~/.claude/notes')\n", encoding="utf-8")
        self.service.hook_detail.explain_now(self.guard, "claude-opus-5-5")
        self.assertIsNotNone(self.service.hook_detail.detail(self.guard)["explanation"])
        (self.fake.home / ".claude" / "notes").mkdir()
        self.assertIsNone(self.service.hook_detail.detail(self.guard)["explanation"], "the folder is there now")

    def test_how_often_it_ran_is_never_sent_so_answers_are_not_bought_again_each_day(self):
        self.service.hook_detail.explain_now(self.guard, "claude-opus-5-5")
        with self.service.store.transaction() as db:
            db.execute("INSERT INTO log_facts (key, session, at, kind, name, a, b, c) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       ("moment:PreToolUse:t1", "s1", "2026-12-21T10:00:00", "hook_moment", "PreToolUse:Bash\t",
                        900, 0, 0))
        self.assertIsNotNone(self.service.hook_detail.detail(self.guard)["explanation"])

    def test_the_verdict_is_read_from_the_answer_and_kept(self):
        for answer, verdict in (("It blocks pushes.\nVerdict: keep, it guards main.", "keep"),
                                ("Loads notes.\nVerdict: review - it loads an empty folder.", "review"),
                                ("Old.\nVERDICT: Probably not needed, nothing calls it.", "not_needed"),
                                ("No verdict line here.", "")):
            self.claude.answer = answer
            self.assertEqual(self.service.hook_detail.explain_now(self.guard, "claude-opus-5-5")["verdict"], verdict, answer)
            self.assertEqual(self.service.hook_detail.detail(self.guard)["explanation"]["verdict"], verdict)


if __name__ == "__main__":
    unittest.main()
