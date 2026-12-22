"""Free fixes for the three hook slips, applied through the guarded settings writer with Undo. A fix is worked out
again from the file as it is now; the page only names which fixes to make. Plugin and managed hooks are never
changed. Reads and writes a fake home only."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skillcheck.runner import remove_tree
from skillcheck.service.api import Service
from skillcheck.service.protocol import ApiError, Channel

from test_claude_code_sources import FakeHome, write_json
from test_mcp_switch import Sink

FORMAT_CS = {"type": "command", "command": "dotnet format --include \"$CLAUDE_FILE_PATH\" --verbosity quiet",
             "timeout": 15000}


class FixHome(unittest.TestCase):
    """A fake home with the C# format hook in your settings and a plugin hook with a millisecond timeout."""

    def setUp(self) -> None:
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-hook-fixes-"))
        self.addCleanup(remove_tree, self.tmp)
        self.fake = FakeHome(self.tmp)
        patcher = mock.patch.dict(os.environ, {"USERPROFILE": str(self.fake.home), "HOME": str(self.fake.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.user = self.fake.home / ".claude" / "settings.json"
        self.write_hooks({"PostToolUse": [{"matcher": "Write(*.cs)", "hooks": [FORMAT_CS]}]})
        write_json(self.fake.p1 / "hooks" / "hooks.json", {"hooks": {"SessionStart": [{"hooks": [
            {"type": "command", "command": "node ${CLAUDE_PLUGIN_ROOT}/start.js", "timeout": 10000}]}]}})
        self.service = Service(Channel(Sink()), home=self.tmp / "app-home", makers=[], claude_home=self.fake.home)
        self.addCleanup(self.service.store.close)
        self.service.hooks.managed_file = self.tmp / "managed" / "managed-settings.json"
        self.service.hook_fixes.pwsh_found = lambda: True
        self.call = self.service.handlers()

    def write_hooks(self, hooks: dict) -> None:
        settings = json.loads(self.user.read_text(encoding="utf-8"))
        write_json(self.user, {**settings, "hooks": hooks})

    def user_hooks(self) -> dict:
        return json.loads(self.user.read_text(encoding="utf-8"))["hooks"]

    def row(self, text: str) -> dict:
        return next(h for h in self.call["hooks.list"]({})["hooks"] if text in (h["command"] or h["detail"]))

    def fixes(self, text: str) -> dict:
        return self.call["hooks.fixes"]({"id": self.row(text)["id"]})

    def apply(self, text: str, codes: list[str], **options) -> dict:
        h = self.row(text)
        return self.call["hooks.fix_apply"]({"id": h["id"], "version": h["version"], "codes": codes,
                                             "options": options})


class HookFixesTest(FixHome):
    # ------------------------------------------------------------------ what's offered
    def test_the_csharp_format_hook_is_offered_all_three_fixes_in_order(self):
        out = self.fixes("dotnet format")
        self.assertTrue(out["fixable"])
        self.assertEqual([f["code"] for f in out["fixes"]], ["matcher_rule", "unset_variable", "ms_timeout"])
        matcher = out["fixes"][0]
        self.assertIn("Write(*.cs)", matcher["change"])
        self.assertEqual(matcher["also"], {"tool": "Edit", "rule": "Edit(*.cs)"})
        self.assertIn("15 seconds", out["fixes"][2]["change"])
        self.assertIn("so it runs after Write", matcher["change"])

    def test_the_matcher_fix_says_the_hook_runs_before_the_tool_when_its_moment_is_before(self):
        from skillcheck.service.hook_fixes import offered
        hook = {"type": "prompt", "prompt": "Remind me to review."}
        before = offered("PreToolUse", "Bash(git push*)", hook, pwsh=False)[0]["change"]
        self.assertIn("so it runs before Bash", before)
        self.assertNotIn("after", before)

    def test_the_preview_shows_the_hook_before_and_after(self):
        h = self.row("dotnet format")
        out = self.call["hooks.fix_preview"]({"id": h["id"], "version": h["version"], "codes": ["ms_timeout"],
                                              "options": {}})
        self.assertIn('"timeout": 15000', out["before"])
        self.assertIn('"timeout": 15', out["after"])
        self.assertNotIn("15000", out["after"])
        self.assertEqual(self.user_hooks()["PostToolUse"][0]["hooks"][0]["timeout"], 15000, "a preview writes nothing")

    def test_a_plugin_hook_is_shown_its_fix_but_never_changed(self):
        out = self.fixes("start.js")
        self.assertFalse(out["fixable"])
        self.assertIn("plugin", out["why_not"])
        self.assertEqual([f["code"] for f in out["fixes"]], ["ms_timeout"])
        with self.assertRaises(ApiError):
            self.apply("start.js", ["ms_timeout"])

    def test_a_hook_holding_a_key_is_not_fixed_here(self):
        self.write_hooks({"Stop": [{"hooks": [{"type": "command", "timeout": 60000,
                                               "command": "curl -H 'Authorization: Bearer " + "x" * 30 + "' h"}]}]})
        out = self.fixes("curl")
        self.assertFalse(out["fixable"])
        self.assertIn("key", out["why_not"])

    def test_the_variable_fix_needs_a_plain_command_and_powershell(self):
        self.write_hooks({"PostToolUse": [{"matcher": "Edit", "hooks": [
            {"type": "command", "command": "cd web && prettier --write \"$CLAUDE_FILE_PATH\""}]}]})
        self.assertEqual(self.fixes("prettier")["fixes"], [], "a chained command needs Claude, not a template")
        self.write_hooks({"PostToolUse": [{"matcher": "Edit", "hooks": [
            {"type": "command", "command": "prettier --write \"$CLAUDE_FILE_PATH\""}]}]})
        self.assertEqual([f["code"] for f in self.fixes("prettier")["fixes"]], ["unset_variable"])
        self.service.hook_fixes.pwsh_found = lambda: False
        self.assertEqual(self.fixes("prettier")["fixes"], [])

    def test_the_matcher_fix_is_not_offered_when_the_hook_already_has_an_if(self):
        self.write_hooks({"PostToolUse": [{"matcher": "Write(*.cs)", "hooks": [
            {"type": "command", "command": "echo hi", "if": "Write(*.md)"}]}]})
        self.assertEqual(self.fixes("echo hi")["fixes"], [])

    # ------------------------------------------------------------------ applying
    def test_applying_all_three_gives_a_hook_that_runs_after_write_and_edit_on_cs_files(self):
        before = json.loads(self.user.read_text(encoding="utf-8"))
        out = self.apply("dotnet format", ["matcher_rule", "unset_variable", "ms_timeout"], also=True)
        [group] = self.user_hooks()["PostToolUse"]
        self.assertEqual(group["matcher"], "Write|Edit")
        self.assertEqual([h["if"] for h in group["hooks"]], ["Write(*.cs)", "Edit(*.cs)"])
        for h in group["hooks"]:
            self.assertEqual((h["command"], h["timeout"]), ("pwsh", 15))
            self.assertEqual(h["args"][:3], ["-NoProfile", "-NonInteractive", "-Command"])
            self.assertIn("tool_input.file_path", h["args"][3])
            self.assertIn("dotnet format --include $p --verbosity quiet", h["args"][3])
            self.assertNotIn("CLAUDE_FILE_PATH", h["args"][3])
        self.call["hooks.undo"]({"change_id": out["change_id"]})
        self.assertEqual(json.loads(self.user.read_text(encoding="utf-8")), before, "Undo puts back the settings")

    def test_without_also_only_the_tool_the_rule_named_is_matched(self):
        self.apply("dotnet format", ["matcher_rule"], also=False)
        [group] = self.user_hooks()["PostToolUse"]
        self.assertEqual(group["matcher"], "Write")
        self.assertEqual([h["if"] for h in group["hooks"]], ["Write(*.cs)"])
        self.assertEqual(group["hooks"][0]["command"], FORMAT_CS["command"], "only the fixes asked for are made")

    def test_every_hook_in_the_group_gets_the_rule(self):
        self.write_hooks({"PreToolUse": [{"matcher": "Bash(git push*)", "hooks": [
            {"type": "prompt", "prompt": "List the commits."}, {"type": "command", "command": "echo push"}]}]})
        self.apply("echo push", ["matcher_rule"])
        [group] = self.user_hooks()["PreToolUse"]
        self.assertEqual(group["matcher"], "Bash")
        self.assertEqual([h["if"] for h in group["hooks"]], ["Bash(git push*)", "Bash(git push*)"])

    def test_npx_is_kept_from_downloading_and_from_reading_the_command_flags(self):
        self.write_hooks({"PostToolUse": [{"matcher": "Edit", "hooks": [
            {"type": "command", "command": "npx prettier --write \"$CLAUDE_FILE_PATH\""}]}]})
        self.apply("npx prettier", ["unset_variable"])
        script = self.user_hooks()["PostToolUse"][0]["hooks"][0]["args"][3]
        self.assertIn("npx --no -- prettier --write $p", script)

    def test_a_fix_the_hook_no_longer_needs_or_a_stale_version_changes_nothing(self):
        h = self.row("dotnet format")
        self.write_hooks({"PostToolUse": [{"matcher": "Write(*.cs)", "hooks": [{**FORMAT_CS, "timeout": 20000}]}]})
        before = self.user.read_bytes()
        with self.assertRaises(ApiError):
            self.call["hooks.fix_apply"]({"id": h["id"], "version": h["version"], "codes": ["ms_timeout"],
                                          "options": {}})
        self.assertEqual(self.user.read_bytes(), before)
        self.write_hooks({"PostToolUse": [{"matcher": "Edit", "hooks": [{"type": "command", "command": "echo ok"}]}]})
        before = self.user.read_bytes()
        with self.assertRaises(ApiError):
            self.apply("echo ok", ["ms_timeout"])
        self.assertEqual(self.user.read_bytes(), before)

    @unittest.skipUnless(shutil.which("pwsh"), "needs PowerShell 7")
    def test_the_fixed_command_reads_the_path_from_its_input_and_runs_in_the_project(self):
        self.write_hooks({"PostToolUse": [{"matcher": "Edit", "hooks": [
            {"type": "command", "command": "Add-Content -LiteralPath \"$CLAUDE_FILE_PATH\" -Value touched"}]}]})
        self.apply("Add-Content", ["unset_variable"])
        hook = self.user_hooks()["PostToolUse"][0]["hooks"][0]
        target = self.tmp / "work" / "a.cs"
        target.parent.mkdir()
        target.write_text("x\n", encoding="utf-8")
        run = subprocess.run([hook["command"], *hook["args"]], input=json.dumps({"tool_input": {
            "file_path": "a.cs"}}), capture_output=True, text=True, timeout=60,
            env={**os.environ, "CLAUDE_PROJECT_DIR": str(target.parent)},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("touched", target.read_text(encoding="utf-8"))
        empty = subprocess.run([hook["command"], *hook["args"]], input="{}", capture_output=True, text=True,
                               timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(empty.returncode, 0, "no path: nothing to do")


if __name__ == "__main__":
    unittest.main()
