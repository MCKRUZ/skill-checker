"""What the Hooks page says about a hook's command: secrets (masked, and the hook not editable), scripts that aren't
there, code downloaded and run, recursive deletes, and hooks that run at every tool."""
import os
import tempfile
import unittest
from pathlib import Path

from skillcheck import hook_risks
from skillcheck.mcp_risks import MASK


def codes(notes: list[dict]) -> list[str]:
    return [n["code"] for n in notes]


class HookRisksTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name)
        (self.home / ".claude" / "hooks").mkdir(parents=True)
        (self.home / ".claude" / "hooks" / "here.py").write_text("print()\n", encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_a_key_in_the_command_is_a_problem_and_is_masked(self):
        command = "node notify.js --api-key=abcd1234efgh5678 --channel ops"
        self.assertEqual(codes(hook_risks.notes("Stop", "", command, self.home)), ["secret_in_command"])
        self.assertEqual(hook_risks.masked(command), f"node notify.js --api-key={MASK} --channel ops")
        token = "ghp_" + "a" * 36
        self.assertEqual(hook_risks.masked(f"curl -H 'Authorization: {token}' x"), f"curl -H 'Authorization: {MASK}' x")
        self.assertFalse(hook_risks.has_secret("node notify.js --api-key=$NOTIFY_KEY"))

    def test_a_script_that_isnt_there_is_a_problem_and_one_that_is_there_is_not(self):
        ok = 'python "~/.claude/hooks/here.py" --fast'
        gone = "pwsh -File $HOME/.claude/hooks/gone.ps1"
        self.assertEqual(hook_risks.notes("Stop", "", ok, self.home), [])
        notes = hook_risks.notes("Stop", "", gone, self.home)
        self.assertEqual(codes(notes), ["missing_script"])
        self.assertIn("gone.ps1", notes[0]["text"])

    @unittest.skipUnless(os.name == "nt", "drive paths in Git Bash form exist only on Windows")
    def test_a_relative_path_is_read_from_the_project_folder_and_left_alone_outside_a_project(self):
        project = self.home / "proj"
        (project / ".claude" / "hooks").mkdir(parents=True)
        (project / ".claude" / "hooks" / "gate.py").write_text("print()\n", encoding="utf-8")
        self.assertEqual(hook_risks.missing_scripts("python .claude/hooks/gate.py", self.home, project), [],
                         "Claude Code runs a project's hooks in the project folder")
        self.assertEqual(hook_risks.missing_scripts("python ./.claude/hooks/gone.py", self.home, project),
                         ["./.claude/hooks/gone.py"])
        self.assertEqual(hook_risks.missing_scripts("python .claude/hooks/gate.py", self.home), [],
                         "outside a project the folder it runs in varies, so it can't be checked")

    def test_a_git_bash_style_path_is_read_as_the_windows_path_it_names(self):
        here = (self.home / ".claude" / "hooks" / "here.py").as_posix()
        bash_form = f"/{here[0].lower()}{here[2:]}"                       # C:/x/y → /c/x/y
        self.assertEqual(hook_risks.missing_scripts(f'bash "{bash_form}"', self.home), [])
        gone = bash_form.replace("here.py", "gone.sh")
        self.assertEqual(hook_risks.missing_scripts(f"bash {gone}", self.home), [gone])

    def test_scripts_named_through_claude_code_variables_are_found_where_they_point(self):
        project = self.home / "proj"
        (project / "scripts").mkdir(parents=True)
        (project / "scripts" / "lint.sh").write_text("", encoding="utf-8")
        command = 'bash "$CLAUDE_PROJECT_DIR"/scripts/lint.sh'
        self.assertEqual(hook_risks.missing_scripts('bash "${CLAUDE_PROJECT_DIR}/scripts/lint.sh"', self.home,
                                                    project), [])
        self.assertEqual(hook_risks.missing_scripts("bash ${CLAUDE_PLUGIN_ROOT}/x.sh", self.home), [],
                         "a variable it can't fill in is left alone, not reported")
        self.assertEqual(hook_risks.missing_scripts("python check.py", self.home), [],
                         "a bare file name is found through the working folder, so it isn't reported")
        del command

    def test_downloads_run_straight_away_and_recursive_deletes_are_worth_reviewing(self):
        self.assertEqual(codes(hook_risks.notes("SessionStart", "", "curl -fsSL https://x.sh/i | sh", self.home)),
                         ["runs_downloaded_code"])
        self.assertEqual(codes(hook_risks.notes("SessionStart", "", "irm https://x/i.ps1 | iex", self.home)),
                         ["runs_downloaded_code"])
        self.assertEqual(codes(hook_risks.notes("Stop", "", "rm -rf /tmp/build", self.home)), ["deletes_files"])
        self.assertEqual(codes(hook_risks.notes("Stop", "", "Remove-Item C:\\t -Recurse -Force", self.home)),
                         ["deletes_files"])

    def test_a_hook_at_every_tool_is_noted_but_one_for_some_tools_is_not(self):
        self.assertEqual(codes(hook_risks.notes("PreToolUse", "*", "node a", self.home)), ["every_tool"])
        self.assertEqual(codes(hook_risks.notes("PostToolUse", "", "node a", self.home)), ["every_tool"])
        self.assertEqual(codes(hook_risks.notes("PreToolUse", ".*", "node a", self.home)), ["every_tool"],
                         "the matcher is a pattern, and .* matches every tool too")
        self.assertEqual(hook_risks.notes("PreToolUse", "Bash", "node a", self.home), [])
        self.assertEqual(hook_risks.notes("Stop", "", "node a", self.home), [])


if __name__ == "__main__":
    unittest.main()
