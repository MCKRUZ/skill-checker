"""Re-importing a skill compares the source with what was last imported from it, not with the newest version:
an improved version must not be buried under a fresh copy of an unchanged source."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from skillcheck.service.api import Service
from skillcheck.service.protocol import Channel

SKILL_MD = "---\nname: tidy\ndescription: Tidies lists.\n---\nSort the list.\n"


class Sink:
    def write(self, text: str) -> None:
        pass

    def flush(self) -> None:
        pass


class ReimportTest(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-reimport-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.service = Service(Channel(Sink()), home=self.tmp / "home", makers=[])
        self.addCleanup(self.service.store.close)
        self.ws = self.service.workspace
        self.src = self.tmp / "src" / "tidy"
        self.src.mkdir(parents=True)
        (self.src / "SKILL.md").write_text(SKILL_MD, encoding="utf-8")
        self.skill = self.ws.import_source(str(self.src))[0]
        self.v1 = self.ws.latest_version(self.skill["id"])
        improved = self.tmp / "improved" / "tidy"
        improved.mkdir(parents=True)
        (improved / "SKILL.md").write_text(SKILL_MD + "Keep the original order.\n", encoding="utf-8")
        self.v2 = self.ws.add_version(self.skill["id"], improved, "maker:test", parent_id=self.v1["id"])

    def numbers(self) -> list[int]:
        rows = self.service.store.all("SELECT number FROM versions WHERE skill_id = ? ORDER BY number",
                                      self.skill["id"])
        return [r["number"] for r in rows]

    def test_an_unchanged_source_after_an_improve_adds_no_version(self):
        self.ws.import_source(str(self.src))

        self.assertEqual(self.numbers(), [1, 2])
        self.assertEqual(self.ws.latest_version(self.skill["id"])["id"], self.v2["id"])

    def test_a_changed_source_becomes_a_new_version_based_on_the_last_import(self):
        (self.src / "SKILL.md").write_text(SKILL_MD + "Upstream fix.\n", encoding="utf-8")

        self.ws.import_source(str(self.src))

        latest = self.ws.latest_version(self.skill["id"])
        self.assertEqual(self.numbers(), [1, 2, 3])
        self.assertEqual((latest["created_by"], latest["parent_id"]), ("import", self.v1["id"]))


if __name__ == "__main__":
    unittest.main()
