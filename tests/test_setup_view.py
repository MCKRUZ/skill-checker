"""The Your setup page end to end, in a fake home: the logs are read, every item is there, items switched off in
Settings are left out, and a fix is previewed, made with a backup, and undone. Never the real home."""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from skillcheck.runner import remove_tree
from skillcheck.service.api import Service
from skillcheck.service.protocol import ApiError, Channel


def ago(days: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def reply(msg: str, at: str, *, read: int, session: str = "s1", agent: bool = False) -> str:
    usage = {"input_tokens": 10, "output_tokens": 100, "cache_read_input_tokens": read,
             "cache_creation_input_tokens": 0, "cache_creation": {"ephemeral_5m_input_tokens": 0,
                                                                   "ephemeral_1h_input_tokens": 0}}
    return json.dumps({"type": "assistant", "timestamp": at, "cwd": "C:\\work", "sessionId": session,
                       "isSidechain": agent, "requestId": "req_" + msg, "uuid": "u-" + msg,
                       "message": {"id": msg, "model": "claude-opus-5-5", "usage": usage, "content": []}})


def event(at: str, **entry) -> str:
    return json.dumps({"timestamp": at, "sessionId": "s1", "cwd": "C:\\work", **entry})


class Sink:
    def write(self, text: str) -> None:
        pass


class FakeJob:
    def step(self, text: str, **_extra) -> None:
        pass

    def emit(self, *_a, **_k) -> None:
        pass

    def cancelled(self) -> bool:
        return False


class SetupPage(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-setup-"))
        self.addCleanup(remove_tree, self.tmp)
        self.home = self.tmp / "claude-home"
        claude = self.home / ".claude"
        (claude / "rules").mkdir(parents=True)
        (claude / "CLAUDE.md").write_text("x" * 4 * 9_000, encoding="utf-8")
        (claude / "settings.json").write_text(json.dumps({"model": "opus"}), encoding="utf-8")
        (self.home / ".claude.json").write_text(json.dumps(
            {"claudeAiMcpEverConnected": ["claude.ai Floot", "claude.ai Gmail"]}), encoding="utf-8")
        at = ago(1)
        lines = [reply("m1", at, read=120_000), reply("m2", ago(0.9), read=700_000)]
        lines += [event(at, type="system", subtype="compact_boundary", uuid=f"c{i}",
                        compactMetadata={"trigger": "auto", "preTokens": 500_000, "postTokens": 40_000,
                                         "durationMs": 60_000}) for i in range(4)]
        lines.append(event(at, type="attachment", uuid="srv", attachment={
            "type": "mcp_instructions_delta", "addedBlocks": [
                "## uuid-gmail\nThis connector is named \"Gmail\", whatever.\n" + "g" * 400,
                "## uuid-floot\nThis connector is named \"Floot\", whatever.\n" + "f" * 4 * 30_000]}))
        lines.append(event(at, type="assistant", uuid="call", message={"content": [
            {"type": "tool_use", "id": "t1", "name": "mcp__uuid-gmail__search", "input": {}}]}))
        log = claude / "projects" / "C--work" / "s1.jsonl"
        log.parent.mkdir(parents=True)
        log.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.service = Service(Channel(Sink()), home=self.tmp / "app", makers=[], claude_home=self.home)
        self.addCleanup(self.service.store.close)
        self.service._read_logs(FakeJob())
        self.call = self.service.handlers()

    def items(self) -> dict[str, dict]:
        return {i["id"]: i for i in self.call["setup.view"]({})["items"]}

    def test_every_item_is_judged_from_what_was_read(self):
        items = self.items()
        self.assertEqual(items["start"]["state"], "bad", "the session started at 120K tokens")
        self.assertEqual(items["always_loaded"]["state"], "warn")
        self.assertEqual(items["server_text"]["rows"][0]["name"], "claude.ai Floot")
        self.assertEqual(items["sessions"]["rows"][0]["compactions"], 4)
        self.assertTrue(any("Squeezed down 4 times" in f for f in items["sessions"]["rows"][0]["flags"]))
        idle = [r["name"] for r in items["unused_connectors"]["rows"]]
        self.assertEqual(idle, ["claude.ai Floot"], "Gmail was used, Floot never")

    def test_items_switched_off_in_settings_are_left_out_but_listed(self):
        self.call["settings.update"]({"changes": {"setup_off": ["sessions", "start"]}})
        page = self.call["setup.view"]({})
        self.assertNotIn("sessions", {i["id"] for i in page["items"]})
        self.assertEqual({s["id"] for s in page["switched_off"]}, {"sessions", "start"})

    def test_a_connector_fix_is_previewed_made_with_a_backup_and_undone(self):
        fix = self.items()["unused_connectors"]["rows"][0]["fix"]
        preview = self.call["setup.preview"]({"fix": fix})
        self.assertTrue(preview["allowed"])
        done = self.call["setup.fix"]({"fix": fix})
        settings = self.home / ".claude" / "settings.json"
        saved = json.loads(settings.read_text(encoding="utf-8"))
        self.assertEqual(saved["deniedMcpServers"], [{"serverName": "claude.ai Floot"}])
        self.assertEqual(saved["model"], "opus")
        self.assertNotIn("claude.ai Floot", {r["name"] for r in self.items()["unused_connectors"]["rows"]})
        self.service.switches.log.undo(done["undo"]["change_id"])
        self.assertEqual(json.loads(settings.read_text(encoding="utf-8")).get("deniedMcpServers"), [],
                         "Floot is back on; the emptied list is kept, as every list switch keeps it")

    def test_an_unknown_fix_is_refused(self):
        with self.assertRaises(ApiError):
            self.call["setup.fix"]({"fix": {"kind": "delete_everything"}})


if __name__ == "__main__":
    unittest.main()
