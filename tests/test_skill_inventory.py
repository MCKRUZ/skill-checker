"""The Skills page lists what Claude Code loads now, read live, with what skillcheck knows about each skill."""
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
        self.assertEqual(only["switch"], {"state": "on", "off_in": [], "on_in": []})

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
