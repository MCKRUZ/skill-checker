"""What skillcheck finds about a hook by looking around this PC: folders it names that are missing or empty, tools it
names that are gone, scripts it hands work to that aren't there. Only whether things exist is read, never what
they hold."""
from __future__ import annotations

import sys
import time
import unittest.mock
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from skillcheck import hook_checks  # noqa: E402
from skillcheck.tool_names import KnownTools  # noqa: E402

from test_claude_code_sources import remove_tree  # noqa: E402

NOW = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)


def known(seen: dict[str, str]) -> KnownTools:
    return KnownTools.build(seen, {}, [], (), NOW)


class HookChecksTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp(prefix="skillcheck-hook-checks-"))
        self.addCleanup(remove_tree, self.home)
        (self.home / ".claude" / "skills" / "learned").mkdir(parents=True)
        (self.home / ".claude" / "sessions").mkdir()
        (self.home / ".claude" / "sessions" / "today.tmp").write_text("notes", encoding="utf-8")
        self.script = self.home / ".claude" / "hooks" / "memory" / "session-start.ps1"
        self.script.parent.mkdir(parents=True)

    def found(self, text: str, known_tools: KnownTools | None = None, plugin_root: Path | None = None,
              project: Path | None = None) -> list[tuple[str, str]]:
        got = hook_checks.findings(text, self.script, self.home, project, plugin_root, known_tools, everywhere=True)
        return [(f["code"], f["text"]) for f in got]

    def test_an_empty_folder_it_loads_from_is_found(self):
        got = self.found('$LearnedDir = "$env:USERPROFILE\\.claude\\skills\\learned"\n')
        self.assertEqual([c for c, _ in got], ["empty_folder"])
        self.assertIn("~/.claude/skills/learned", got[0][1])

    def test_a_folder_that_holds_files_is_fine(self):
        self.assertEqual(self.found('$SessionsDir = "$env:USERPROFILE\\.claude\\sessions"\n'), [])

    def test_a_missing_folder_is_found_in_every_way_of_writing_home(self):
        for line in ('DIR="$HOME/.claude/gone"', "d = os.path.expanduser('~/.claude/gone')",
                     'd = Path.home() / ".claude" / "gone"', "const d = path.join(os.homedir(), '.claude', 'gone');",
                     'set D=%USERPROFILE%\\.claude\\gone', 'D="${HOME}/.claude/gone"'):
            got = self.found(line + "\n")
            self.assertEqual([c for c, _ in got], ["missing_path"], line)
            self.assertIn("~/.claude/gone", got[0][1], line)

    def test_a_file_it_may_create_is_judged_by_its_folder(self):
        self.assertEqual(self.found('LOG="$HOME/.claude/sessions/new.log"\n'), [], "the folder is there")
        got = self.found('LOG="$HOME/.claude/logs/hook.log"\n')
        self.assertEqual([c for c, _ in got], ["missing_path"])
        self.assertIn("~/.claude/logs", got[0][1])
        self.assertNotIn("hook.log", got[0][1])

    def test_a_path_built_while_it_runs_is_never_guessed(self):
        for line in ('$p = "$env:USERPROFILE\\.claude\\$name"', 'ls ~/.claude/skills/*/SKILL.md',
                     'p="$HOME/.claude/${DIR}/x"', 'p = Path.home() / ".claude" / name'):
            self.assertEqual(self.found(line + "\n"), [], line)

    def test_a_path_that_leaves_its_folder_is_never_touched(self):
        """A network path would make Windows offer the user's sign-in to that machine just to check it exists."""
        touched: list[str] = []
        real_exists = Path.exists

        def watch(p: Path, *a, **k) -> bool:
            touched.append(str(p))
            return real_exists(p, *a, **k)

        lines = ['p = Path.home() / "//evil-host/share" / "x"', 'p = Path.home() / "C:/Windows" / "x"',
                 "p = path.join(os.homedir(), '\\\\\\\\evil-host\\\\share', 'x')", 'p="$HOME/../../evil"',
                 'p = Path.home() / ".." / "other"']
        with unittest.mock.patch.object(Path, "exists", watch):
            for line in lines:
                self.assertEqual(self.found(line + "\n"), [], line)
        self.assertFalse([t for t in touched if "evil" in t or "Windows" in t or "other" in t], touched)

    def test_a_long_crafted_line_is_read_quickly(self):
        lines = ["x = os.homedir(), " + "'a', " * 5000 + "!", "p = Path.home()" + ' / "a"' * 5000 + " / x",
                 "$HOME" + "/a" * 20000 + "$"]
        for line in lines:
            started = time.perf_counter()
            self.found(line + "\n")
            self.assertLess(time.perf_counter() - started, 1.0, line[:40])

    def test_paths_in_comments_are_not_judged(self):
        self.assertEqual(self.found("# old notes lived in ~/.claude/gone\n// see ~/.claude/gone2\n"), [])

    def test_a_plugin_folder_is_judged_only_when_known(self):
        root = self.home / "plugin"
        root.mkdir()
        self.assertEqual(self.found('node "${CLAUDE_PLUGIN_ROOT}/data/cache"\n'), [])
        got = self.found('node "${CLAUDE_PLUGIN_ROOT}/data/cache"\n', plugin_root=root)
        self.assertEqual([c for c, _ in got], ["missing_path"])

    def test_each_folder_is_named_once(self):
        got = self.found('a="$HOME/.claude/gone"\nb="$HOME/.claude/gone"\n')
        self.assertEqual(len(got), 1)

    def test_a_tool_no_session_has_had_lately_is_found(self):
        text = 'Write-Output "Available Sessions (query via mcp__agentmemory__memory_smart_search)"\n'
        tools = known({"mcp__agentmemory__memory_smart_search": "2026-08-04T10:00:00",
                       "mcp__github__get_me": "2026-12-20T10:00:00"})
        got = self.found(text, tools)
        self.assertEqual([c for c, _ in got], ["gone_tool"])
        self.assertIn("mcp__agentmemory__memory_smart_search", got[0][1])
        self.assertEqual(self.found("call mcp__github__get_me\n", tools), [])

    def test_tools_are_not_judged_before_the_logs_are_read(self):
        self.assertEqual(self.found("use mcp__agentmemory__memory_smart_search\n", None), [])

    def test_a_script_it_hands_work_to_that_is_missing_is_found(self):
        text = '. "$PSScriptRoot\\..\\hook-profile.ps1" -HookId "x"\n'
        got = self.found(text)
        self.assertEqual([c for c, _ in got], ["missing_hand_off"])
        self.assertIn("hook-profile.ps1", got[0][1])
        (self.script.parent.parent / "hook-profile.ps1").write_text("", encoding="utf-8")
        self.assertEqual(self.found(text), [])

    def test_a_bare_script_name_is_never_reported_missing(self):
        self.assertEqual(self.found("python helper.py\nnode lib/util.js\n"), [])


if __name__ == "__main__":
    unittest.main()
