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

    def test_a_hook_says_why_it_is_there_from_its_scripts_opening_note_with_any_key_masked(self):
        script = self.fake.home / ".claude" / "hooks" / "my guards" / "guard.py"
        script.parent.mkdir(parents=True)
        script.write_text(f'"""\nBlocks risky pushes, using {TOKEN} to ask the server.\n"""\n', encoding="utf-8")
        settings = json.loads(self.user.read_text(encoding="utf-8"))
        settings["hooks"]["PreToolUse"].append({"hooks": [command(f'python "{script.as_posix()}"')]})
        write_json(self.user, settings)
        listed = self.listed()
        guard = next(h for h in listed["hooks"] if "guard.py" in h["command"])
        self.assertTrue(guard["purpose"].startswith("Blocks risky pushes"))
        self.assertEqual((guard["purpose_from"], guard["family"]), ("script", "my guards"))
        self.assertEqual(Path(guard["script"]), script)
        self.assertNotIn(TOKEN, json.dumps(listed), "a key in a script's note never leaves the engine")

    def test_a_hook_whose_arguments_are_listed_apart_is_read_whole_everywhere(self):
        # Claude Code's exec form: `command` is the program and `args` its arguments, run with no shell.
        script = self.fake.proj_a / ".claude" / "hooks" / "gate.ps1"
        script.parent.mkdir(parents=True)
        script.write_text("# Stops a push until the review passes.\nWrite-Output ok\n", encoding="utf-8")
        project = self.fake.proj_a / ".claude" / "settings.json"
        write_json(project, {"hooks": {
            "PreToolUse": [{"matcher": "Bash", "hooks": [
                {"type": "command", "command": "pwsh",
                 "args": ["-NoProfile", "-File", "${CLAUDE_PROJECT_DIR}/.claude/hooks/gate.ps1"]},
                {"type": "command", "command": "pwsh",
                 "args": ["-File", "${CLAUDE_PROJECT_DIR}/.claude/hooks/gone.ps1"]},
                {"type": "command", "command": "curl", "args": ["-H", f"Authorization: Bearer {TOKEN}"]}]}]}})
        listed = self.listed()
        gate = next(h for h in listed["hooks"] if "gate.ps1" in h["command"])
        self.assertEqual(gate["command"], 'pwsh -NoProfile -File ${CLAUDE_PROJECT_DIR}/.claude/hooks/gate.ps1')
        self.assertEqual((Path(gate["script"]), gate["purpose"]), (script, "Stops a push until the review passes."))
        self.assertFalse(gate["editable"], "the editor changes `command` only, which would leave the args behind")
        self.assertTrue(gate["exec_form"])
        with self.assertRaises(ApiError):
            self.call["hooks.edit"]({**self.ref(gate), "changes": {"command": "echo replaced"}})
        gone = next(h for h in listed["hooks"] if "gone.ps1" in h["command"])
        self.assertIn("missing_script", [n["code"] for n in gone["notes"]])
        curl = next(h for h in listed["hooks"] if h["command"].startswith("curl"))
        self.assertIn("secret_in_command", [n["code"] for n in curl["notes"]])
        self.assertNotIn(TOKEN, json.dumps(listed))
        detail = self.call["hooks.detail"]({"id": gate["id"]})
        self.assertEqual(Path(detail["scan"]["script"]), script, "Explain reads the script the args name")
        self.call["hooks.turn_off"](self.ref(gate))
        self.assertIn("gate.ps1", self.listed()["aside"][0]["text"])

    def test_a_prompt_hook_says_why_with_its_prompt(self):
        hi = self.hook("Say hi")
        self.assertEqual((hi["purpose"], hi["purpose_from"], hi["family"]), ("Say hi", "prompt", ""))

    def test_an_inline_command_has_no_note_and_no_folder(self):
        first = self.hook("echo first")
        self.assertEqual((first["purpose"], first["purpose_from"], first["family"], first["script"]), ("", "", "", ""))

    def test_a_plugin_hook_without_a_note_uses_its_hook_file_then_its_plugin_description(self):
        hooks = json.loads(self.plugin_hooks.read_text(encoding="utf-8"))
        write_json(self.plugin_hooks, {**hooks, "description": "Formats files after each edit."})
        write_json(self.fake.p1 / ".claude-plugin" / "plugin.json",
                   {"name": "p1", "skills": ["./extra/e1"], "description": "Tidies code."})
        fmt = self.hook("fmt.sh")
        self.assertEqual((fmt["purpose"], fmt["purpose_from"], fmt["family"]),
                         ("Formats files after each edit.", "hooks_file", "p1@m"))
        write_json(self.plugin_hooks, hooks)
        fmt = self.hook("fmt.sh")
        self.assertEqual((fmt["purpose"], fmt["purpose_from"]), ("Tidies code.", "plugin"))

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

    def test_a_prompt_shown_masked_is_never_offered_for_editing(self):
        """The editor starts from the masked text, so saving it would write the mask over the real words."""
        settings = json.loads(self.user.read_text(encoding="utf-8"))
        secret = "Authorization: Bearer abc123def456ghi"
        settings["hooks"]["UserPromptSubmit"] = [{"hooks": [{"type": "prompt", "prompt": f"Check deploys. {secret}"}]}]
        write_json(self.user, settings)
        found = self.hook("Check deploys")
        self.assertNotIn("abc123def456ghi", found["detail"])
        self.assertFalse(found["editable"])
        with self.assertRaises(ApiError):
            self.call["hooks.edit"]({**self.ref(found), "changes": {"prompt": found["detail"]}})
        self.assertIn(secret, json.dumps(self.user_hooks()))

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
