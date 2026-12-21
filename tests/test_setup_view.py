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


GMAIL = "59667cfb-278e-4ebc-bbd7-f71528b49421"
FLOOT = "a5f76dc3-70f0-44e9-9a46-6c081de398bd"
TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
SECRET_HOOK = f"node notify.js --token {TOKEN}"


def named(server: str, name: str) -> str:
    return f"## {server}\nThis connector is named \"{name}\", whatever its own instructions below say.\n"


class Sink:
    def write(self, text: str) -> None:
        pass

    def flush(self) -> None:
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
                named(GMAIL, "Gmail") + "g" * 400, named(FLOOT, "Floot") + "f" * 4 * 30_000]}))
        lines.append(event(at, type="assistant", uuid="call", message={"content": [
            {"type": "tool_use", "id": "t1", "name": f"mcp__{GMAIL}__search", "input": {}}]}))
        lines.append(event(at, type="attachment", uuid="hook", attachment={
            "type": "hook_success", "hookEvent": "PostToolUse", "command": SECRET_HOOK, "durationMs": 2500}))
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

    def test_settings_can_switch_every_item_the_page_shows(self):
        checks = {c["id"]: c["title"] for c in self.call["setup.checks"]({})}
        self.assertEqual({i["id"]: i["title"] for i in self.items().values()}, checks)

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

    def test_a_slow_hook_is_shown_with_any_key_in_its_command_masked(self):
        [row] = self.items()["slow_hooks"]["rows"]
        self.assertEqual(row["average_ms"], 2500)
        self.assertNotIn(TOKEN, json.dumps(self.call["setup.view"]({})))
        self.assertNotIn(TOKEN, json.dumps(self.service.store.all("SELECT name FROM log_facts")))

    def test_a_name_two_servers_claim_names_neither_and_each_keeps_its_id(self):
        other = "0123abcd-0000-4000-8000-0123456789ab"
        log = self.home / ".claude" / "projects" / "C--work" / "s1.jsonl"
        with log.open("a", encoding="utf-8") as f:
            f.write(event(ago(0.5), type="attachment", uuid="srv2", attachment={
                "type": "mcp_instructions_delta", "addedBlocks": [named(other, "Floot") + "x" * 40]}) + "\n")
        self.service._read_logs(FakeJob())
        rows = self.items()["server_text"]["rows"]
        self.assertEqual({r["id"] for r in rows}, {GMAIL, FLOOT, other})
        self.assertEqual([r["name"] for r in rows if r["id"] == FLOOT], [FLOOT], "Floot is claimed twice")
        settings = self.home / ".claude" / "settings.json"
        settings.write_text(json.dumps({"deniedMcpServers": [{"serverName": "claude.ai Floot"}]}), encoding="utf-8")
        self.assertEqual({r["id"] for r in self.items()["server_text"]["rows"]}, {GMAIL, FLOOT, other},
                         "turning a name off never hides a server whose name is in doubt")

    def test_spend_shows_the_governor_and_the_open_5_hour_window_against_its_limit(self):
        items = self.items()
        self.assertEqual((items["governor"]["state"], items["five_hours"]["value"]), ("unknown", "No window open now"),
                         "no governor installed, and the last reply was 21 hours ago")
        guard = self.home / ".claude" / "hooks" / "spend-guard"
        guard.mkdir(parents=True)
        (guard / "config.json").write_text(json.dumps({"five_hour_limit_usd": 0.0001, "weekly_limit_usd": 1000,
                                                       "week_reset_weekday": 3, "week_reset_hour": 14}))
        log = self.home / ".claude" / "projects" / "C--work" / "s1.jsonl"
        with log.open("a", encoding="utf-8") as f:
            f.write(reply("m3", ago(0.05), read=50_000) + "\n")
        self.service._read_logs(FakeJob())
        items = self.items()
        self.assertEqual(items["governor"]["state"], "warn", "installed, but its hooks aren't in settings.json")
        self.assertEqual(items["five_hours"]["state"], "bad", "the reply an hour ago costs more than the limit")
        self.assertEqual(items["week"]["state"], "good")

    def sighting(self, days: float, uuid: str, names: list[str]) -> None:
        log = self.home / ".claude" / "projects" / "C--work" / "s1.jsonl"
        with log.open("a", encoding="utf-8") as f:
            f.write(event(ago(days), type="attachment", uuid=uuid, attachment={
                "type": "deferred_tools_delta", "addedNames": names, "addedLines": names}) + "\n")

    def own_skill(self, name: str, body: str) -> Path:
        folder = self.home / ".claude" / "skills" / name
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Helps. Use when asked.\n---\n{body}\n",
                                         encoding="utf-8")
        return folder

    def test_skills_that_name_tools_you_no_longer_have_are_listed(self):
        self.sighting(60, "old", ["mcp__gitnexus__query", "mcp__youtube__searchVideos"])
        self.sighting(1, "new", ["mcp__youtube__searchVideos"])
        self.own_skill("old-helper", "Call `mcp__gitnexus__query` first.")
        self.own_skill("fine-helper", "Search with `mcp__youtube__searchVideos`.")
        self.service._read_logs(FakeJob())
        item = self.items()["missing_tools"]
        self.assertEqual(item["state"], "warn")
        self.assertEqual([(r["name"], r["tools"]) for r in item["rows"]], [("old-helper", ["mcp__gitnexus__query"])])

    def test_no_tool_is_called_gone_while_the_logs_are_still_being_read_again(self):
        self.sighting(60, "old", ["mcp__gitnexus__query"])
        self.own_skill("old-helper", "Call `mcp__gitnexus__query` first.")
        self.service.store.set_setting("facts.reader", "0")

        class Stopped(FakeJob):
            def cancelled(self) -> bool:
                return True

        with self.assertRaises(ApiError):
            self.service.facts.scan(Stopped())
        item = self.items()["missing_tools"]
        self.assertEqual((item["state"], item.get("rows") or []), ("unknown", []))

    def test_names_you_retire_in_settings_are_looked_for(self):
        self.own_skill("gateway-helper", "Use the Bifrost tools.")
        self.assertEqual(self.items()["missing_tools"]["rows"], [])
        self.call["settings.update"]({"changes": {"retired_tools": [" Bifrost ", "bifrost", ""]}})
        self.assertEqual(self.service.settings.get("retired_tools"), ["Bifrost"])
        self.assertEqual([r["tools"] for r in self.items()["missing_tools"]["rows"]], [["Bifrost"]])

    def test_a_check_names_the_tools_a_skill_relies_on_that_are_gone(self):
        self.sighting(60, "old", ["mcp__gitnexus__query"])
        self.sighting(1, "new", ["mcp__youtube__searchVideos"])
        self.service._read_logs(FakeJob())
        folder = self.own_skill("old-helper", "Use mcp__gitnexus__query.")
        skill_id = self.service.workspace.import_source(str(folder))[0]["id"]
        self.call["checks.start"]({"skill_id": skill_id, "options": {"only": ["builtin-tools"]}})
        self.service.jobs.wait_all(timeout=30)
        check = self.service.store.all("SELECT * FROM checks ORDER BY rowid")[-1]
        [run] = self.service.checks.report(check["id"])["report"]["results"][0]["runs"]
        self.assertEqual((run["status"], [f["rule"] for f in run["findings"]]), ("ok", ["tool-gone"]))

    def test_an_unknown_fix_is_refused(self):
        with self.assertRaises(ApiError):
            self.call["setup.fix"]({"fix": {"kind": "delete_everything"}})


if __name__ == "__main__":
    unittest.main()
