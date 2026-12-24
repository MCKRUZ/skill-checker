"""The hooks review board: every hook in one of four groups, each with the plain reasons it is there.
  * worth a look: something found on this PC, Claude's verdict says review or not needed, its moment never came in
    30 days, or it is slow at a moment that comes at every step;
  * not reviewed: nothing found and nobody has marked it;
  * kept: its owner looked and marked it, and neither its settings entry nor its script has changed since;
  * off: set aside, or its plugin is off."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from skillcheck.runner import remove_tree
from skillcheck.service.api import Service
from skillcheck.service.protocol import Channel

from test_claude_code_sources import FakeHome, write_json
from test_hook_detail import FakeClaude
from test_mcp_switch import Sink

RECENT = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S")


class HookReviewTest(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-hook-review-"))
        self.addCleanup(remove_tree, self.tmp)
        self.fake = FakeHome(self.tmp)
        patcher = mock.patch.dict(os.environ, {"USERPROFILE": str(self.fake.home), "HOME": str(self.fake.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.hooks_dir = self.fake.home / ".claude" / "hooks"
        self.hooks_dir.mkdir(parents=True)
        (self.hooks_dir / "fine.py").write_text("print('ok')\n", encoding="utf-8")
        (self.hooks_dir / "lost.py").write_text("D = os.path.expanduser('~/.claude/gone')\n", encoding="utf-8")
        self.user = self.fake.home / ".claude" / "settings.json"
        settings = json.loads(self.user.read_text(encoding="utf-8"))
        write_json(self.user, {**settings, "hooks": {
            "Stop": [{"hooks": [{"type": "command", "command": "python ~/.claude/hooks/fine.py"},
                                {"type": "command", "command": "python ~/.claude/hooks/lost.py"}]}],
            "PreToolUse": [{"matcher": "Agent", "hooks": [{"type": "command", "command": "echo agent"}]},
                           {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo bash"}]}]}})
        self.service = Service(Channel(Sink()), home=self.tmp / "app-home", makers=[], claude_home=self.fake.home)
        self.addCleanup(self.service.store.close)
        self.claude = FakeClaude("It does a thing.\nVerdict: keep, it works.")
        self.service.hook_detail.ask = self.claude
        self.fine = f"{self.user}#Stop#0#0"
        self.lost = f"{self.user}#Stop#0#1"
        self.agent = f"{self.user}#PreToolUse#0#0"
        self.bash = f"{self.user}#PreToolUse#1#0"

    def board(self) -> dict[str, dict]:
        got = self.service.handlers()["hooks.review"]({})
        return {card["id"]: card for card in got["hooks"]}

    def fact(self, key: str, kind: str, name: str, a: int = 0) -> None:
        with self.service.store.transaction() as db:
            db.execute("INSERT INTO log_facts (key, session, at, kind, name, a, b, c) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       (key, "s1", RECENT, kind, name, a, 0, 0))

    def test_a_hook_with_something_found_is_worth_a_look_and_says_why(self):
        cards = self.board()
        self.assertEqual(cards[self.lost]["group"], "look")
        self.assertTrue(any("~/.claude/gone" in r for r in cards[self.lost]["reasons"]))
        self.assertEqual((cards[self.fine]["group"], cards[self.fine]["reasons"]), ("unreviewed", []))

    def test_a_hook_that_never_runs_because_of_its_settings_is_worth_a_look_and_can_be_fixed(self):
        settings = json.loads(self.user.read_text(encoding="utf-8"))
        settings["hooks"]["PostToolUse"] = [{"matcher": "Write(*.cs)", "hooks": [
            {"type": "command", "command": "dotnet format --include \"$CLAUDE_FILE_PATH\"", "timeout": 15000}]}]
        write_json(self.user, settings)
        card = self.board()[f"{self.user}#PostToolUse#0#0"]
        self.assertEqual(card["group"], "look")
        self.assertEqual(len([r for r in card["reasons"] if "never" in r or "seconds" in r]), 3, card["reasons"])
        self.assertTrue(card["fix"])
        self.assertFalse(self.board()[self.fine]["fix"])
        self.service.hook_detail.explain_now(f"{self.user}#PostToolUse#0#0", "claude-opus-5-5")
        self.assertIn("written like a permission rule", self.claude.sent[-1].split("<found>")[-1])

    def test_a_kept_mark_holds_only_while_the_hook_and_its_script_are_unchanged(self):
        self.service.handlers()["hooks.keep"]({"id": self.lost, "reason": "it makes the folder itself"})
        card = self.board()[self.lost]
        self.assertEqual((card["group"], card["kept_reason"]), ("kept", "it makes the folder itself"))
        (self.hooks_dir / "lost.py").write_text("D = os.path.expanduser('~/.claude/gone2')\n", encoding="utf-8")
        self.assertEqual(self.board()[self.lost]["group"], "look", "its script changed")
        self.service.handlers()["hooks.keep"]({"id": self.fine})
        settings = json.loads(self.user.read_text(encoding="utf-8"))
        settings["hooks"]["Stop"][0]["hooks"][0]["timeout"] = 30
        write_json(self.user, settings)
        self.assertEqual(self.board()[self.fine]["group"], "unreviewed", "its settings entry changed")

    def test_an_empty_folder_alone_is_left_to_claudes_verdict(self):
        (self.fake.home / ".claude" / "queue").mkdir()
        (self.hooks_dir / "fine.py").write_text("Q = os.path.expanduser('~/.claude/queue')\n", encoding="utf-8")
        self.assertEqual(self.board()[self.fine]["group"], "unreviewed", "a queue is empty once it is sent")
        self.claude.answer = "Sends a queue.\nVerdict: review, its queue folder is empty."
        self.service.hook_detail.explain_now(self.fine, "claude-opus-5-5")
        self.assertEqual(self.board()[self.fine]["group"], "look")
        self.assertTrue(self.board()[self.fine]["fix"], "Claude says to review it, so Claude may be asked for a fix")

    def test_clearing_a_mark_puts_it_back(self):
        self.service.handlers()["hooks.keep"]({"id": self.fine})
        self.service.handlers()["hooks.unkeep"]({"id": self.fine})
        self.assertEqual(self.board()[self.fine]["group"], "unreviewed")

    def test_claudes_verdict_shows_and_a_doubtful_one_is_worth_a_look(self):
        self.claude.answer = "Prints ok.\nVerdict: probably not needed, it does nothing useful."
        self.service.hook_detail.explain_now(self.fine, "claude-opus-5-5")
        card = self.board()[self.fine]
        self.assertEqual((card["group"], card["verdict"]), ("look", "not_needed"))
        self.assertIn("Verdict: probably not needed, it does nothing useful.", card["verdict_line"])
        self.assertFalse(card["fix"], "a hook that isn't needed is turned off, not rewritten")

    def test_a_hook_whose_moment_never_came_is_worth_a_look_once_the_logs_are_read(self):
        self.fact("call:1", "tool_call", "Bash\t/p")
        self.assertEqual(self.board()[self.agent]["group"], "unreviewed", "the logs aren't read whole yet")
        with mock.patch.object(self.service.facts, "caught_up", return_value=True):
            cards = self.board()
        self.assertEqual(cards[self.agent]["group"], "look")
        self.assertTrue(any("30 days" in r for r in cards[self.agent]["reasons"]))
        self.assertEqual(cards[self.bash]["group"], "unreviewed")

    def test_a_hook_that_is_slow_at_every_step_is_worth_a_look(self):
        for n in range(3):
            self.fact(f"hook:{n}", "hook", "Stop\tpython ~/.claude/hooks/fine.py", 3000)
        card = self.board()[self.fine]
        self.assertEqual(card["group"], "look")
        self.assertTrue(any("3.0 s" in r for r in card["reasons"]), card["reasons"])

    def test_a_hook_set_aside_is_off_and_can_be_put_back(self):
        row = next(r for r in self.service.hooks.list()["hooks"] if r["id"] == self.fine)
        self.service.hooks.turn_off(row["file"], row["event"], row["group"], row["index"], row["version"])
        off = [c for c in self.service.handlers()["hooks.review"]({})["hooks"] if c["group"] == "off"]
        self.assertEqual(len(off), 1)
        self.assertTrue(off[0]["aside_id"])


if __name__ == "__main__":
    unittest.main()
