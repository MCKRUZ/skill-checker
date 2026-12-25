"""The Projects page: every project Claude Code has opened, and what loads in each, read live from its files."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skillcheck import claude_code
from skillcheck.runner import remove_tree
from skillcheck.service.api import Service
from skillcheck.service.projects import log_folder
from skillcheck.service.protocol import Channel

from test_claude_code_sources import FakeHome
from test_mcp_switch import Sink


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


class ProjectsTest(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-proj-"))
        self.addCleanup(remove_tree, self.tmp)
        self.fake = FakeHome(self.tmp)
        patcher = mock.patch.dict(os.environ, {"USERPROFILE": str(self.fake.home), "HOME": str(self.fake.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.service = Service(Channel(Sink()), home=self.tmp / "app-home", makers=[], claude_home=self.fake.home)
        self.addCleanup(self.service.store.close)

    def listed(self) -> dict[str, dict]:
        return {Path(r["path"]).name: r for r in self.service.handlers()["projects.list"]({})["projects"]}

    def edit_claude_json(self, change) -> None:
        path = self.fake.home / ".claude.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(json.dumps(data), encoding="utf-8")

    def test_each_project_lists_its_own_skills_and_home_is_not_a_project(self):
        listed = self.listed()
        self.assertEqual(set(listed), {"proj-a", "proj-b"})
        # "shared" sits in proj-a but is linked into the personal folder, so it loads everywhere, not as proj-a's;
        # "borrowed" is proj-b's own link to proj-a's skill, so it loads in proj-b, under the name in its file.
        self.assertEqual(listed["proj-a"]["skills"], ["only-a"])
        self.assertEqual(listed["proj-b"]["skills"], ["b1", "only-a"])
        self.assertEqual(listed["proj-a"]["name"], "proj-a")
        self.assertEqual(listed["proj-b"]["plugins_own"], ["projplug@m"])   # its skill "pp" shows under it

    def test_a_personal_skill_switched_off_in_one_project_shows_there_only(self):
        write_json(self.fake.proj_b / ".claude" / "settings.local.json", {"skillOverrides": {"own-a": "off"}})
        listed = self.listed()
        self.assertEqual(listed["proj-b"]["skills_off"], ["own-a"])
        self.assertEqual(listed["proj-a"]["skills_off"], [])

    def test_a_personal_skill_user_only_in_one_project_is_named_there_apart_from_off(self):
        write_json(self.fake.proj_b / ".claude" / "settings.local.json",
                   {"skillOverrides": {"own-a": "user-invocable-only"}})
        listed = self.listed()
        self.assertEqual((listed["proj-b"]["skills_user"], listed["proj-b"]["skills_off"]), (["own-a"], []))
        self.assertEqual(listed["proj-a"]["skills_user"], [])

    def test_a_skill_shows_as_different_exactly_where_it_is_set_another_way_than_everywhere(self):
        values = {"on": "on", "off": "off", "user": "user-invocable-only"}
        user = self.fake.home / ".claude" / "settings.json"
        before = json.loads(user.read_text(encoding="utf-8"))
        for everywhere, wide in values.items():
            for here, local in values.items():
                with self.subTest(everywhere=everywhere, here=here):
                    write_json(user, {**before, "skillOverrides": {"own-a": wide}})
                    write_json(self.fake.proj_b / ".claude" / "settings.local.json",
                               {"skillOverrides": {"own-a": local}})
                    listed = self.listed()
                    want = {s: ["own-a"] if s == here != everywhere else [] for s in values}
                    self.assertEqual({s: listed["proj-b"][f"skills_{s}"] for s in values}, want)
                    self.assertEqual([listed["proj-a"][f"skills_{s}"] for s in values], [[], [], []])

    def test_switches_match_the_name_in_the_skill_file_not_the_folder(self):
        folder = self.fake.home / ".claude" / "skills" / "folder-x"
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text("---\nname: named-x\ndescription: d\n---\nbody\n", encoding="utf-8")
        write_json(self.fake.proj_a / ".claude" / "settings.local.json", {"skillOverrides": {"named-x": "off"}})
        self.assertEqual(self.listed()["proj-a"]["skills_off"], ["named-x"])

    def test_a_skill_off_everywhere_is_not_counted_as_off_in_each_project(self):
        write_json(self.fake.home / ".claude" / "settings.json", {"skillOverrides": {"own-a": "off"}})
        self.assertEqual(self.listed()["proj-b"]["skills_off"], [])

    def test_a_plugin_switched_the_other_way_in_one_project_shows_there(self):
        plugin = next(p for p in claude_code.plugins(self.fake.home) if p.project is None)
        on_now = self.service.switches.plugins.state(
            self.service.switches.snapshot(), plugin, claude_code.project_labels(claude_code.projects(self.fake.home)))[0]
        write_json(self.fake.proj_a / ".claude" / "settings.local.json", {"enabledPlugins": {plugin.id: not on_now}})
        listed = self.listed()
        self.assertIn({"id": plugin.id, "on": not on_now}, listed["proj-a"]["plugins_differ"])
        self.assertNotIn(plugin.id, [d["id"] for d in listed["proj-b"]["plugins_differ"]])

    def test_a_tool_server_switched_off_in_one_project_does_not_start_there(self):
        def add(data: dict) -> None:
            data["mcpServers"] = {"gh": {"command": "gh-mcp"}}
            key = next(k for k in data["projects"] if k.endswith("proj-b"))
            data["projects"][key]["disabledMcpServers"] = ["gh"]
        self.edit_claude_json(add)
        listed = self.listed()
        self.assertIn("gh", listed["proj-a"]["servers_on"])
        self.assertNotIn("gh", listed["proj-b"]["servers_on"])

    def test_instruction_and_settings_files_are_listed_when_present(self):
        (self.fake.proj_a / "CLAUDE.md").write_text("# a", encoding="utf-8")
        write_json(self.fake.proj_a / ".mcp.json", {"mcpServers": {}})
        listed = self.listed()
        self.assertEqual([Path(f).name for f in listed["proj-a"]["memory"]], ["CLAUDE.md"])
        self.assertIn(".mcp.json", [Path(f).name for f in listed["proj-a"]["settings"]])
        self.assertEqual(listed["proj-b"]["memory"], [])

    def test_last_used_comes_from_the_newest_session_log_and_sorts_first(self):
        logs = log_folder(self.fake.home, self.fake.proj_b.resolve())
        logs.mkdir(parents=True)
        (logs / "s1.jsonl").write_text("{}\n", encoding="utf-8")
        os.utime(logs / "s1.jsonl", (1_800_000_000, 1_800_000_000))
        rows = self.service.handlers()["projects.list"]({})["projects"]
        self.assertEqual(Path(rows[0]["path"]).name, "proj-b")
        self.assertEqual(rows[0]["last_used"], "2027-01-15T08:00:00+00:00")
        self.assertIsNone(rows[1]["last_used"])

    def test_the_log_folder_name_matches_claude_codes(self):
        self.assertEqual(log_folder(Path("/h"), Path(r"C:\work\my_app.v2")).name, "C--work-my-app-v2")
