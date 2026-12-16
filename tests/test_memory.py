"""The Memory & rules page: every CLAUDE.md, rule and auto-memory file Claude Code reads, each listed once with
when it loads and what is wrong with it; and the guarded edits, set-asides and undos for yours and your projects'.
Reads and writes a fake home only."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skillcheck.runner import remove_tree
from skillcheck.service.api import Service
from skillcheck.service.memory import glob_match, imports, rule_paths
from skillcheck.service.projects import log_folder
from skillcheck.service.protocol import ApiError, Channel
from skillcheck.text_files import digest

from test_claude_code_sources import FakeHome, write_json
from test_mcp_switch import Sink


def md(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class MemoryTest(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-memory-"))
        self.addCleanup(remove_tree, self.tmp)
        self.fake = FakeHome(self.tmp)
        patcher = mock.patch.dict(os.environ, {"USERPROFILE": str(self.fake.home), "HOME": str(self.fake.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        claude = self.fake.home / ".claude"
        self.user = md(claude / "CLAUDE.md", "# Mine\n\nSee @docs/extra.md and @~/.claude/rules/style.md.\n")
        md(self.fake.home / ".claude" / "docs" / "extra.md", "extra\n")
        self.style = md(claude / "rules" / "style.md", "---\npaths:\n  - \"**/*.ts\"\n---\n# Style\n")
        md(claude / "rules" / "team" / "review.md", "# Always\n")
        md(claude / "rules" / ".old" / "gone.md", "# hidden folder\n")
        self.proj = md(self.fake.proj_a / "CLAUDE.md", "# A\n\nRun `npm start -w\n@pkg/shell` to see it.\n")
        md(self.fake.proj_a / "CLAUDE.local.md", "# A, mine only\n")
        md(self.fake.proj_a / ".claude" / "rules" / "api.md", "---\npaths: src/api/**, tests/api/**\n---\nx\n")
        self.broken = md(self.fake.proj_b / ".claude" / "rules" / "open.md", "---\npaths: x\n# never closed\n")
        notes = log_folder(self.fake.home, self.fake.proj_a) / "memory"
        self.auto = md(notes / "MEMORY.md", "".join(f"- note {i}\n" for i in range(300)))
        md(notes / "topic.md", "a topic\n")
        self.service = Service(Channel(Sink()), home=self.tmp / "app-home", makers=[], claude_home=self.fake.home)
        self.addCleanup(self.service.store.close)
        self.service.memory.managed_file = self.tmp / "managed" / "CLAUDE.md"
        self.call = self.service.handlers()

    def listed(self) -> dict[str, dict]:
        return {f"{r['scope']}:{r['kind']}:{r['project_name']}:{r['name']}": r
                for r in self.call["memory.list"]({})["items"]}

    def test_every_file_claude_code_reads_is_listed_once(self):
        items = self.listed()
        self.assertEqual(sorted(items), [
            "local:memory:proj-a:CLAUDE.local.md",
            "project:auto:proj-a:MEMORY.md",
            "project:memory:proj-a:CLAUDE.md",
            "project:rule:proj-a:api.md",
            "project:rule:proj-b:open.md",
            "user:memory::CLAUDE.md",
            "user:rule::style.md",
            "user:rule::team/review.md",
        ], "home is listed as a project too; its .claude files must not show twice, and hidden folders are skipped")

    def test_rules_say_which_files_they_load_for(self):
        items = self.listed()
        self.assertEqual(items["user:rule::style.md"]["paths"], ["**/*.ts"])
        self.assertEqual(items["project:rule:proj-a:api.md"]["paths"], ["src/api/**", "tests/api/**"],
                         "one comma-separated line is a list too")
        self.assertEqual(items["user:rule::team/review.md"]["paths"], [])
        self.assertIn("isn't closed", items["project:rule:proj-b:open.md"]["problems"][0])

    def test_auto_memory_counts_only_what_loads(self):
        auto = self.listed()["project:auto:proj-a:MEMORY.md"]
        self.assertEqual(auto["lines"], 300)
        self.assertEqual(auto["tokens"], round(len("".join(f"- note {i}\n" for i in range(200))[:-1]) / 4),
                         "only the first 200 lines load")
        self.assertEqual(auto["topics"], 1)

    def test_imports_are_checked_outside_code_even_when_a_code_span_wraps_a_line(self):
        user = self.listed()["user:memory::CLAUDE.md"]
        self.assertEqual([(i["path"], i["found"]) for i in user["imports"]],
                         [("docs/extra.md", True), ("~/.claude/rules/style.md", True)])
        self.assertEqual(self.listed()["project:memory:proj-a:CLAUDE.md"]["imports"], [])
        found = imports("Use @a\\b.md and @c/d.md\n\n```\n@e/f.md\n```\n", self.tmp)
        self.assertEqual([(i["path"], i["backslash"]) for i in found], [("a\\b.md", True), ("c/d.md", False)])

    def test_settings_can_exclude_a_file_or_switch_auto_memory_off(self):
        write_json(self.fake.proj_a / ".claude" / "settings.local.json",
                   {"claudeMdExcludes": ["**/proj-a/CLAUDE.local.md"], "autoMemoryEnabled": False})
        items = self.listed()
        self.assertEqual(items["local:memory:proj-a:CLAUDE.local.md"]["off"], "excluded")
        self.assertEqual(items["project:auto:proj-a:MEMORY.md"]["off"], "auto_memory_off")
        self.assertEqual(items["project:memory:proj-a:CLAUDE.md"]["off"], "")

    def test_edit_set_aside_and_undo_go_through_the_guarded_writer(self):
        style = self.listed()["user:rule::style.md"]
        opened = self.call["memory.get"]({"file": style["file"]})
        with self.assertRaises(ApiError, msg="an edit that leaves the --- block open isn't saved"):
            self.call["memory.save"]({"file": style["file"], "text": "---\npaths: x\n", "version": opened["version"]})
        with self.assertRaises(ApiError, msg="a stale version is refused"):
            self.call["memory.save"]({"file": style["file"], "text": "# New\n", "version": "stale"})
        saved = self.call["memory.save"]({"file": style["file"], "text": "# New\n", "version": opened["version"]})
        self.assertEqual(self.style.read_text(encoding="utf-8"), "# New\n")
        self.call["memory.undo"]({"change_id": saved["id"]})
        self.assertTrue(self.style.read_text(encoding="utf-8").startswith("---\npaths:"))
        aside = self.call["memory.aside"]({"file": str(self.proj), "version": digest(self.proj.read_bytes())})
        self.assertFalse(self.proj.exists())
        self.assertEqual([a["id"] for a in self.call["memory.list"]({})["aside"]], [aside["id"]])
        self.call["memory.undo"]({"change_id": aside["id"]})
        self.assertTrue(self.proj.exists())

    def test_files_it_does_not_list_or_your_organizations_are_not_changed(self):
        managed = md(self.service.memory.managed_file, "# Policy\n")
        self.assertFalse(self.listed()["managed:memory::CLAUDE.md"]["editable"])
        for file in (managed, self.tmp / "elsewhere.md"):
            with self.assertRaises(ApiError):
                self.call["memory.save"]({"file": str(file), "text": "x\n", "version": "v"})


class HelpersTest(unittest.TestCase):
    def test_glob_match_follows_settings_globs_on_windows_paths(self):
        self.assertTrue(glob_match("**/monorepo/CLAUDE.md", r"C:\work\monorepo\CLAUDE.md"))
        self.assertTrue(glob_match("C:/work/*/CLAUDE.md", r"C:\work\a\CLAUDE.md"))
        self.assertFalse(glob_match("C:/work/*/CLAUDE.md", r"C:\work\a\b\CLAUDE.md"))
        self.assertTrue(glob_match("**/*.{md,txt}", "/x/y.txt"))

    def test_rule_paths_without_frontmatter_load_everywhere(self):
        self.assertEqual(rule_paths("# no frontmatter\n"), [])


if __name__ == "__main__":
    unittest.main()
