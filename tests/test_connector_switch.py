"""Turning a claude.ai connector off for Claude Code on this computer: an entry in deniedMcpServers in the user's
settings, written with a backup and put back by Undo. Everything runs in a fake home, never the real one."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from skillcheck.runner import remove_tree
from skillcheck.service.connector_switch import ConnectorSwitch
from skillcheck.service.protocol import ApiError
from skillcheck.service.store import Store
from skillcheck.service.switch_log import SwitchLog


class ConnectorSwitchTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-connectors-"))
        self.addCleanup(remove_tree, self.tmp)
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        (self.home / ".claude.json").write_text(json.dumps(
            {"claudeAiMcpEverConnected": ["claude.ai Canva", "claude.ai Floot", "not a connector"]}), encoding="utf-8")
        self.settings = self.home / ".claude" / "settings.json"
        self.settings.write_text(json.dumps({"model": "opus", "deniedMcpServers": [{"serverUrl": "https://x"}]}),
                                 encoding="utf-8")
        self.store = Store(self.tmp / "app.db")
        self.addCleanup(self.store.close)
        self.backups = self.tmp / "backups"
        self.log = SwitchLog(self.store, self.backups)
        self.switch = ConnectorSwitch(self.log, self.home)

    def saved(self) -> dict:
        return json.loads(self.settings.read_text(encoding="utf-8"))

    def test_only_claude_ai_connectors_are_listed(self):
        self.assertEqual(self.switch.names(), ["claude.ai Canva", "claude.ai Floot"])

    def test_off_adds_one_entry_keeps_the_rest_and_undo_puts_it_back(self):
        done = self.switch.apply("claude.ai Floot", "off")
        self.assertEqual(self.saved()["deniedMcpServers"],
                         [{"serverUrl": "https://x"}, {"serverName": "claude.ai Floot"}])
        self.assertEqual(self.saved()["model"], "opus")
        self.assertTrue(any(self.backups.rglob("*")), "the file was backed up before the change")
        self.assertEqual(self.switch.denied(), {"claude.ai Floot"})
        self.log.undo(done["changes"][0]["id"])
        self.assertEqual(self.saved()["deniedMcpServers"], [{"serverUrl": "https://x"}])

    def test_on_takes_the_entry_out(self):
        self.switch.apply("claude.ai Canva", "off")
        self.switch.apply("claude.ai Canva", "on")
        self.assertEqual(self.switch.denied(), set())

    def test_a_switch_that_changes_nothing_or_names_an_unknown_connector_is_refused(self):
        self.switch.apply("claude.ai Floot", "off")
        with self.assertRaises(ApiError):
            self.switch.apply("claude.ai Floot", "off")
        with self.assertRaises(ApiError):
            self.switch.apply("claude.ai Nowhere", "off")
        preview = self.switch.preview("claude.ai Nowhere", "off")
        self.assertFalse(preview["allowed"])

    def test_the_preview_says_exactly_what_will_be_written(self):
        preview = self.switch.preview("claude.ai Canva", "off")
        self.assertTrue(preview["allowed"])
        self.assertIn("Add claude.ai Canva to deniedMcpServers", preview["steps"][0])


if __name__ == "__main__":
    unittest.main()
