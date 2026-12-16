"""The Agents and Commands pages: every subagent and custom command Claude Code can load, named and ranked as
Claude Code does, and the guarded edits, set-asides and undos for your own and your projects' files. Reads and
writes a fake home only."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skillcheck.runner import remove_tree
from skillcheck.service.api import Service
from skillcheck.service.protocol import ApiError, Channel
from skillcheck.text_files import digest

from test_claude_code_sources import FakeHome
from test_mcp_switch import Sink


def md(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def agent(path: Path, name: str, description: str = "Does things") -> Path:
    return md(path, f"---\nname: {name}\ndescription: {description}\nmodel: sonnet\n---\nYou are {name}.\n")


class PartsTest(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-parts-"))
        self.addCleanup(remove_tree, self.tmp)
        self.fake = FakeHome(self.tmp)
        patcher = mock.patch.dict(os.environ, {"USERPROFILE": str(self.fake.home), "HOME": str(self.fake.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        claude = self.fake.home / ".claude"
        self.planner = agent(claude / "agents" / "mine" / "planner.md", "planner")
        self.reviewer = agent(claude / "agents" / "reviewer.md", "reviewer")
        md(claude / "agents" / "README.md", "Notes about my agents.\n")
        agent(self.fake.proj_a / ".claude" / "agents" / "rev.md", "reviewer", "Reviews proj-a's way")
        self.audit = md(claude / "commands" / "audit.md", "# Audit the setup\n\nCheck everything.\n")
        md(claude / "commands" / "own-a.md", "---\ndescription: Same name as a skill\n---\nx\n")
        md(claude / "commands" / "frontend" / "component.md", "---\ndescription: Make a component\n---\nx\n")
        md(self.fake.proj_b / ".claude" / "commands" / "b1.md", "---\ndescription: Like proj-b's skill\n---\n")
        agent(self.fake.p1 / "agents" / "review" / "security.md", "security")
        self.service = Service(Channel(Sink()), home=self.tmp / "app-home", makers=[], claude_home=self.fake.home)
        self.addCleanup(self.service.store.close)
        self.call = self.service.handlers()

    def listed(self, kind: str) -> dict[str, dict]:
        return {f"{r['scope']}:{r['name'] or Path(r['file']).name}": r
                for r in self.call["parts.list"]({"kind": kind})["items"]}

    def test_agents_are_named_by_their_frontmatter_from_every_folder_and_subfolder(self):
        items = self.listed("agents")
        self.assertIn("user:planner", items, "a subfolder of the agents folder is read too")
        self.assertEqual(items["user:planner"]["fields"], {"model": "sonnet"})
        self.assertIn("project:reviewer", items)
        self.assertEqual(items["project:reviewer"]["project_name"], "proj-a")
        plugin = items["plugin:p1:review:security"]
        self.assertEqual((plugin["plugin"], plugin["plugin_on"], plugin["editable"]), ("p1@m", True, False))
        notes = items["user:README.md"]
        self.assertEqual(notes["name"], "")
        self.assertEqual(notes["tokens"], 0, "a file without a name isn't loaded, so it costs nothing")
        self.assertIn("It has no name, so Claude Code won't load it as an agent", notes["problems"])

    def test_a_projects_agent_replaces_yours_with_the_same_name_there(self):
        items = self.listed("agents")
        self.assertEqual((items["user:reviewer"]["replaced_by"], items["user:reviewer"]["replaced_in"]),
                         ("project", ["proj-a"]))
        self.assertEqual(items["user:planner"]["replaced_in"], [])

    def test_commands_are_named_by_their_path_and_a_skill_with_the_same_name_wins(self):
        items = self.listed("commands")
        self.assertEqual(items["user:frontend:component"]["description"], "Make a component")
        self.assertEqual(items["user:audit"]["description"], "Audit the setup",
                         "without a description, the first line of text stands in")
        self.assertEqual(items["user:own-a"]["replaced_by"], "skill", "own-a is a personal skill too")
        self.assertEqual(items["project:b1"]["replaced_by"], "skill", "proj-b has its own skill b1")
        self.assertEqual(items["user:audit"]["replaced_by"], "")

    def test_an_edit_is_saved_through_the_guarded_writer_and_undone(self):
        opened = self.call["parts.get"]({"kind": "agents", "file": str(self.planner)})
        new = opened["text"].replace("Does things", "Plans the work")
        change = self.call["parts.save"]({"kind": "agents", "file": str(self.planner), "text": new,
                                          "version": opened["version"]})
        self.assertIn("Plans the work", self.planner.read_text(encoding="utf-8"))
        again = self.call["parts.get"]({"kind": "agents", "file": str(self.planner)})
        self.assertEqual([h["id"] for h in again["history"]], [change["id"]])
        self.call["parts.undo"]({"change_id": change["id"]})
        self.assertEqual(self.planner.read_text(encoding="utf-8"), opened["text"])

    def test_an_agent_that_would_stop_loading_is_not_saved(self):
        opened = self.call["parts.get"]({"kind": "agents", "file": str(self.planner)})
        for broken in (opened["text"].replace("description: Does things\n", ""),
                       opened["text"].replace("model: sonnet\n---\n", "model: sonnet\n")):
            with self.assertRaisesRegex(ApiError, "Not saved"):
                self.call["parts.save"]({"kind": "agents", "file": str(self.planner), "text": broken,
                                         "version": opened["version"]})
        self.assertEqual(self.planner.read_text(encoding="utf-8"), opened["text"])

    def test_only_files_claude_code_loads_from_your_folders_and_projects_can_be_changed(self):
        stray = md(self.tmp / "elsewhere.md", "---\nname: x\ndescription: y\n---\n")
        plugin_file = self.fake.p1 / "agents" / "review" / "security.md"
        for file, why in ((stray, "isn't one Claude Code loads"), (plugin_file, "plugin's own files")):
            with self.assertRaisesRegex(ApiError, why):
                self.call["parts.save"]({"kind": "agents", "file": str(file), "text": "---\nname: x\n---\n",
                                         "version": digest(file.read_bytes())})
        with self.assertRaisesRegex(ApiError, "kind must be"):
            self.call["parts.list"]({"kind": "hooks"})

    def test_set_aside_moves_the_file_out_and_undo_puts_it_back(self):
        version = digest(self.audit.read_bytes())
        change = self.call["parts.aside"]({"kind": "commands", "file": str(self.audit), "version": version})
        self.assertFalse(self.audit.exists())
        listing = self.call["parts.list"]({"kind": "commands"})
        self.assertNotIn("user:audit", self.listed("commands"))
        self.assertEqual([a["name"] for a in listing["aside"]], ["audit"])
        self.assertTrue(Path(change["moved_to"]).is_file(), "set aside, not deleted")
        self.call["parts.undo"]({"change_id": change["id"]})
        self.assertEqual(digest(self.audit.read_bytes()), version)
        self.assertEqual(self.call["parts.list"]({"kind": "commands"})["aside"], [])

    def test_undo_never_overwrites_an_edit_made_after_the_change(self):
        opened = self.call["parts.get"]({"kind": "agents", "file": str(self.reviewer)})
        change = self.call["parts.save"]({"kind": "agents", "file": str(self.reviewer),
                                          "text": opened["text"] + "More.\n", "version": opened["version"]})
        self.reviewer.write_text(self.reviewer.read_text(encoding="utf-8") + "Hand edit.\n", encoding="utf-8")
        with self.assertRaisesRegex(ApiError, "changed outside skillcheck"):
            self.call["parts.undo"]({"change_id": change["id"]})
        self.assertTrue(self.reviewer.read_text(encoding="utf-8").endswith("Hand edit.\n"))


if __name__ == "__main__":
    unittest.main()
