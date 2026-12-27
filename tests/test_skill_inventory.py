"""The Skills page lists what Claude Code loads now, read live, with what skillcheck knows about each skill."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skillcheck import claude_code
from skillcheck.runner import remove_tree
from skillcheck.service.api import Service
from skillcheck.service.protocol import Channel
from skillcheck.service.usage import NOT_IMPORTED

from test_claude_code_sources import FakeHome
from test_mcp_switch import Sink


class SkillInventoryTest(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-inv-"))
        self.addCleanup(remove_tree, self.tmp)
        self.fake = FakeHome(self.tmp)
        patcher = mock.patch.dict(os.environ, {"USERPROFILE": str(self.fake.home), "HOME": str(self.fake.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.service = Service(Channel(Sink()), home=self.tmp / "app-home", makers=[], claude_home=self.fake.home)
        self.addCleanup(self.service.store.close)
        self.call = self.service.handlers()

    def listed(self) -> dict[str, dict]:
        return {s["ref"]: s for s in self.call["skills.inventory"]({})["skills"]}

    def by_name(self, name: str) -> dict:
        return next(s for s in self.listed().values() if s["name"] == name)

    def test_it_lists_every_skill_claude_code_loads_and_nothing_else(self):
        listed = self.listed()
        self.assertEqual(set(listed), {f.ref for f in claude_code.find_skills(self.fake.home)})
        self.assertFalse([s for s in listed.values() if ".trash" in s["path"] or "stray" in s["path"]])

    def test_a_skill_not_on_the_board_is_read_from_its_own_folder(self):
        own = self.by_name("own-a")
        self.assertEqual((own["description"], own["tokens"], own["via"], own["applies"]), ("d", 2, "own", "global"))
        self.assertEqual((own["board_id"], own["verdict"], own["usage"], own["install"]), (None, None, None, None))
        self.assertEqual(own["switch"]["state"], "on")

    def write_own(self, description: str) -> None:
        own = Path(self.by_name("own-a")["path"]) / "SKILL.md"
        own.write_text(f"---\nname: own-a\ndescription: {description}\n---\nx", encoding="utf-8")

    def test_a_long_description_is_shown_whole(self):
        # A description ends with when to use the skill, so a cut one hides what decides if Claude picks it.
        whole = "What it is for. " * 150 + "Use when choosing between two servers."
        self.write_own(whole)
        self.assertEqual(whole, self.by_name("own-a")["description"])
        self.service.workspace.import_source(claude_code.SOURCE)
        self.assertEqual(whole, self.by_name("own-a")["description"])

    def test_a_description_edited_after_import_is_the_one_shown(self):
        self.service.workspace.import_source(claude_code.SOURCE)
        self.write_own("What Claude reads now")
        own = self.by_name("own-a")
        self.assertIsNotNone(own["board_id"])
        self.assertEqual("What Claude reads now", own["description"])

    def chat(self, content: str, names: list[str], cwd: Path) -> None:
        log = self.fake.home / ".claude" / "projects" / "p" / "chat.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(json.dumps({"timestamp": "2026-12-20T05:00:00Z", "cwd": str(cwd), "attachment": {
            "type": "skill_listing", "isInitial": True, "content": content, "names": names}}), encoding="utf-8")

    def test_it_says_what_the_newest_chat_showed_claude(self):
        names = {s["name"]: s for s in self.listed().values() if not s["plugin"] and not s["project"]}
        self.assertEqual({""}, {s["listed"] for s in names.values()})
        self.assertIsNone(self.call["skills.inventory"]({})["listing"])
        self.chat("- own-a\n- other: Something", ["own-a", "other"], self.tmp / "somewhere")
        self.assertEqual("name", self.by_name("own-a")["listed"])
        summary = self.call["skills.inventory"]({})["listing"]
        self.assertEqual({"seen_at": "2026-12-20T05:00:00Z", "project_name": "somewhere", "tokens": 6,
                          "skills": 2, "full": 1, "cut": 0, "name_only": 1, "connector": 0}, summary)

    def test_it_counts_the_skills_that_come_from_claude_ai_connectors(self):
        # A connector's skills are listed under the connector's id, which is a UUID; they fill the list in every chat.
        uid = "a5f76dc3-70f0-44e9-9a46-6c081de398bd"
        self.chat(f"- own-a\n- {uid}:app-calls\n- {uid}:csv-handling\n- not-a-uuid:skill: Whole",
                  ["own-a", f"{uid}:app-calls", f"{uid}:csv-handling", "not-a-uuid:skill"], self.tmp / "somewhere")
        summary = self.call["skills.inventory"]({})["listing"]
        self.assertEqual((4, 3, 2), (summary["skills"], summary["name_only"], summary["connector"]))

    def test_a_projects_skill_only_counts_in_that_projects_chats(self):
        skill = next(s for s in self.listed().values() if s["via"] == "project")
        name = Path(skill["path"]).name
        self.chat(f"- {name}", [name], self.tmp / "somewhere")
        self.assertEqual("", self.listed()[skill["ref"]]["listed"])
        self.chat(f"- {name}", [name], Path(skill["project"]) / ".claude" / "worktrees" / "x")
        self.service.inventory.listings._read.clear()
        self.assertEqual("name", self.listed()[skill["ref"]]["listed"])

    def test_a_skill_only_the_user_can_start_takes_no_room(self):
        own = Path(self.by_name("own-a")["path"]) / "SKILL.md"
        own.write_text("---\nname: own-a\ndescription: d\ndisable-model-invocation: true\n---\nx", encoding="utf-8")
        self.assertEqual((0, True), (self.by_name("own-a")["tokens"], self.by_name("own-a")["hidden"]))

    def test_a_skill_not_on_the_board_still_carries_its_runs(self):
        ref = self.by_name("own-a")["ref"]
        runs = {"uses": 3, "uses_30d": 1, "uses_60d": 2, "uses_90d": 3, "last_used": "2026-12-10T10:00:00Z"}
        with mock.patch.object(self.service.usage, "by_skill", lambda _rows: {NOT_IMPORTED + ref: runs}):
            own = self.by_name("own-a")
        self.assertEqual((own["board_id"], own["usage"]), (None, runs))

    def test_its_board_copy_brings_the_last_check(self):
        self.service.workspace.import_source(claude_code.SOURCE)
        row = self.service.store.one("SELECT * FROM skills WHERE name = 'own-a'")
        with mock.patch.object(self.service.checks, "latest_for_version",
                               lambda _vid: {"verdict": "PASS", "finished_at": "2026-12-15T10:00:00"}):
            own = self.by_name("own-a")
        self.assertEqual((own["board_id"], own["verdict"], own["checked_at"]),
                         (row["id"], "PASS", "2026-12-15T10:00:00"))

    def test_a_project_skill_names_its_project(self):
        only = self.by_name("only-a")
        self.assertEqual((only["applies"], only["project_name"]), ("project", "proj-a"))
        self.assertEqual(only["switch"], {"state": "on", "off_in": [], "on_in": [], "user_in": []})

    def test_a_plugin_skill_follows_its_plugin(self):
        d1 = self.by_name("d1")
        self.assertEqual((d1["via"], d1["plugin"], d1["plugin_on"], d1["switch"]), ("plugin", "p1@m", True, None))
        self.assertIsNone(self.by_name("own-a")["plugin_on"])

    def test_a_skill_skillcheck_installed_is_tagged(self):
        self.service.workspace.import_source(claude_code.SOURCE)
        row = self.service.store.one("SELECT * FROM skills WHERE name = 'own-a'")
        version = self.service.store.one("SELECT * FROM versions WHERE skill_id = ?", row["id"])
        target = self.fake.home / ".claude" / "skills" / "own-a"
        self.service.store.insert("installs", {"id": "inst1", "skill_id": row["id"], "version_id": version["id"],
                                               "target_path": str(target), "verdict": "PASS", "digest": "x",
                                               "installed_at": "2026-12-15T09:00:00"})
        self.assertEqual(self.by_name("own-a")["install"],
                         {"id": "inst1", "installed_at": "2026-12-15T09:00:00", "verdict": "PASS"})
        self.assertIsNone(self.by_name("only-a")["install"])


if __name__ == "__main__":
    unittest.main()
