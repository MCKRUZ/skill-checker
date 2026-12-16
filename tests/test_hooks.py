"""The Hooks page: every hook from your settings, your projects' and your plugins', each listed once with notes; and
turning one off, putting it back, editing it and undoing, all through the guarded settings writer. A key in a
command never leaves the engine. Reads and writes a fake home only."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skillcheck.runner import remove_tree
from skillcheck.service.api import Service
from skillcheck.service.protocol import ApiError, Channel

from test_claude_code_sources import FakeHome, write_json
from test_mcp_switch import Sink

TOKEN = "ghp_" + "b" * 36


def command(text: str, **extra) -> dict:
    return {"type": "command", "command": text, **extra}


class HooksTest(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-hooks-"))
        self.addCleanup(remove_tree, self.tmp)
        self.fake = FakeHome(self.tmp)
        patcher = mock.patch.dict(os.environ, {"USERPROFILE": str(self.fake.home), "HOME": str(self.fake.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.user = self.fake.home / ".claude" / "settings.json"
        settings = json.loads(self.user.read_text(encoding="utf-8"))
        write_json(self.user, {**settings, "hooks": {
            "PreToolUse": [{"matcher": "Bash", "hooks": [command("echo first"), command("echo second", timeout=5)]},
                           {"matcher": "Write", "hooks": [command("echo write")]}],
            "Stop": [{"hooks": [command(f"curl -H 'Authorization: Bearer {TOKEN}' https://example.test")]}],
        }})
        self.local = self.fake.proj_a / ".claude" / "settings.local.json"
        write_json(self.local, {"disableAllHooks": True,
                                "hooks": {"SessionStart": [{"hooks": [{"type": "prompt", "prompt": "Say hi"}]}]}})
        self.plugin_hooks = self.fake.p1 / "hooks" / "hooks.json"
        write_json(self.plugin_hooks, {"hooks": {"PostToolUse": [{"matcher": "*", "hooks": [
            command("${CLAUDE_PLUGIN_ROOT}/hooks/fmt.sh")]}]}})
        self.service = Service(Channel(Sink()), home=self.tmp / "app-home", makers=[], claude_home=self.fake.home)
        self.addCleanup(self.service.store.close)
        self.service.hooks.managed_file = self.tmp / "managed" / "managed-settings.json"
        self.call = self.service.handlers()

    def listed(self) -> dict:
        return self.call["hooks.list"]({})

    def hook(self, text: str) -> dict:
        return next(h for h in self.listed()["hooks"] if text in (h["command"] or h["detail"]))

    def ref(self, h: dict) -> dict:
        return {k: h[k] for k in ("file", "event", "group", "index", "version")}

    def user_hooks(self) -> dict:
        return json.loads(self.user.read_text(encoding="utf-8")).get("hooks", {})

    def test_every_source_is_listed_once_with_where_it_comes_from(self):
        hooks = self.listed()["hooks"]
        by_text = {(h["command"] or h["detail"]): h for h in hooks}
        self.assertEqual(len(hooks), 6, "home is also listed as a project; its settings must not show twice")
        self.assertEqual(by_text["echo second"]["scope"], "user")
        self.assertEqual(by_text["echo second"]["timeout"], 5)
        self.assertEqual(by_text["Say hi"]["scope"], "local")
        self.assertEqual(by_text["Say hi"]["type"], "prompt")
        self.assertEqual(by_text["Say hi"]["project_name"], "proj-a")
        plugin = by_text["${CLAUDE_PLUGIN_ROOT}/hooks/fmt.sh"]
        self.assertEqual((plugin["scope"], plugin["plugin"], plugin["plugin_on"]), ("plugin", "p1@m", True))
        self.assertFalse(plugin["can_turn_off"] or plugin["editable"], "a plugin's update would undo the change")
        codes = {n["code"] for n in plugin["notes"]}
        self.assertIn("every_tool", codes)
        self.assertIn("missing_script", codes, "the plugin's own root is used to find its script")

    def test_disable_all_hooks_is_reported_with_its_file(self):
        self.assertEqual([(d["scope"], d["project_name"]) for d in self.listed()["disabled_by"]], [("local", "proj-a")])

    def test_a_key_in_a_command_is_masked_never_sent_and_blocks_editing(self):
        stop = self.hook("curl")
        self.assertNotIn(TOKEN, json.dumps(self.listed()))
        self.assertEqual(stop["notes"][0]["code"], "secret_in_command")
        self.assertFalse(stop["editable"])
        with self.assertRaises(ApiError):
            self.call["hooks.edit"]({**self.ref(stop), "changes": {"command": "echo replaced"}})
        changed = self.call["hooks.turn_off"](self.ref(stop))
        self.assertNotIn(TOKEN, json.dumps(changed))
        self.assertNotIn(TOKEN, json.dumps(self.listed()["aside"]), "a turned-off hook is shown masked too")
        self.assertNotIn(TOKEN, json.dumps(self.call["hooks.undo"]({"change_id": changed["change_id"]})))
        with self.assertRaises(ApiError, msg="the generic undo would hand back the raw settings values"):
            self.call["switch.undo"]({"change_id": changed["change_id"]})

    def test_turning_off_takes_out_one_hook_and_keeps_it_to_put_back(self):
        before = self.user_hooks()
        change = self.call["hooks.turn_off"](self.ref(self.hook("echo first")))
        self.assertEqual(self.user_hooks()["PreToolUse"][0]["hooks"], [command("echo second", timeout=5)])
        self.assertEqual([a["text"] for a in self.listed()["aside"]], ["echo first"])
        self.call["hooks.undo"]({"change_id": change["change_id"]})
        self.assertEqual(self.user_hooks(), before)
        self.assertEqual(self.listed()["aside"], [], "undoing the turn-off forgets the kept copy")

    def test_put_back_returns_the_hook_to_its_matcher_group_and_can_be_undone(self):
        self.call["hooks.turn_off"](self.ref(self.hook("echo write")))
        self.assertNotIn({"matcher": "Write", "hooks": [command("echo write")]}, self.user_hooks()["PreToolUse"])
        aside = self.listed()["aside"][0]
        put = self.call["hooks.put_back"]({"aside_id": aside["id"]})
        self.assertIn({"matcher": "Write", "hooks": [command("echo write")]}, self.user_hooks()["PreToolUse"])
        self.assertEqual(self.listed()["aside"], [])
        self.call["hooks.undo"]({"change_id": put["change_id"]})
        self.assertEqual([a["id"] for a in self.listed()["aside"]], [aside["id"]], "it is kept again")

    def test_turning_off_the_last_hook_of_an_event_removes_the_event(self):
        self.call["hooks.turn_off"](self.ref(self.hook("curl")))
        self.assertNotIn("Stop", self.user_hooks())

    def test_a_hook_changed_outside_skillcheck_is_not_touched(self):
        first = self.hook("echo first")
        hooks = self.user_hooks()
        hooks["PreToolUse"][0]["hooks"][0]["command"] = "echo changed by hand"
        settings = json.loads(self.user.read_text(encoding="utf-8"))
        write_json(self.user, {**settings, "hooks": hooks})
        for name, extra in (("hooks.turn_off", {}), ("hooks.edit", {"changes": {"timeout": 9}})):
            with self.assertRaises(ApiError):
                self.call[name]({**self.ref(first), **extra})
        self.assertEqual(self.user_hooks(), hooks)

    def test_edit_changes_the_command_and_timeout_and_checks_them(self):
        second = self.hook("echo second")
        self.call["hooks.edit"]({**self.ref(second), "changes": {"command": "echo 2nd", "timeout": 30}})
        self.assertEqual(self.user_hooks()["PreToolUse"][0]["hooks"][1], command("echo 2nd", timeout=30))
        edited = self.hook("echo 2nd")
        self.call["hooks.edit"]({**self.ref(edited), "changes": {"timeout": None}})
        self.assertEqual(self.user_hooks()["PreToolUse"][0]["hooks"][1], command("echo 2nd"))
        latest = self.hook("echo 2nd")
        for bad in ({"command": "  "}, {"timeout": 0}, {"timeout": True}, {"timeout": "5"}, {}):
            with self.assertRaises(ApiError, msg=str(bad)):
                self.call["hooks.edit"]({**self.ref(latest), "changes": bad})
        prompt = self.hook("Say hi")
        self.call["hooks.edit"]({**self.ref(prompt), "changes": {"prompt": "Say hello"}})
        self.assertEqual(self.hook("Say hello")["scope"], "local")

    def test_files_that_are_not_yours_are_refused(self):
        plugin = self.hook("fmt.sh")
        with self.assertRaises(ApiError):
            self.call["hooks.turn_off"](self.ref(plugin))
        write_json(self.service.hooks.managed_file, {"allowManagedHooksOnly": True,
                                                     "hooks": {"Stop": [{"hooks": [command("echo policy")]}]}})
        managed = self.hook("echo policy")
        self.assertEqual(managed["scope"], "managed")
        self.assertTrue(self.listed()["managed_only"])
        with self.assertRaises(ApiError):
            self.call["hooks.turn_off"](self.ref(managed))
        with self.assertRaises(ApiError):
            self.call["hooks.turn_off"]({**self.ref(self.hook("echo first")), "file": str(self.tmp / "other.json")})


if __name__ == "__main__":
    unittest.main()
