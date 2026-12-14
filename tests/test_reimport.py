"""Re-importing a skill compares the source with what was last imported from it, not with the newest version:
an improved version must not be buried under a fresh copy of an unchanged source."""
import os
import shutil
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skillcheck.runner import remove_tree
from skillcheck.service import workspace
from skillcheck.service.api import Service
from skillcheck.service.protocol import ApiError, Channel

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
        self.addCleanup(remove_tree, self.tmp)       # copies keep read-only flags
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

    def test_a_failed_copy_leaves_no_skill_or_version_folder_behind(self):
        # A half-made v<n> folder would block every later import of the skill at that number.
        src = self.tmp / "src3" / "broken"
        src.mkdir(parents=True)
        (src / "SKILL.md").write_text(SKILL_MD.replace("tidy", "broken"), encoding="utf-8")

        def failing_copy(src_dir, dest, claimed=False):
            (dest / "half.md").write_text("half", encoding="utf-8")
            raise OSError("disk full")

        with mock.patch.object(workspace, "copy_skill", failing_copy), self.assertRaises(ApiError):
            self.ws.import_source(str(src))

        self.assertIsNone(self.service.store.one("SELECT id FROM skills WHERE name = 'broken'"))
        self.assertEqual([p.name for p in self.ws.root.iterdir()], [self.skill["id"]])
        self.assertEqual(self.ws.import_source(str(src))[0]["name"], "broken")

    def test_a_failure_after_the_copy_leaves_no_version_folder_and_the_next_import_works(self):
        # Hashing the copy can fail (an antivirus lock on new files), and so can recording it. Either way a
        # leftover v3 folder would make every later import or improve of this skill fail at v3.
        real_digest, real_insert = workspace.digest, self.service.store.insert

        def digest_fails(path):
            if "v3" in Path(path).parts:
                raise PermissionError("locked")
            return real_digest(path)

        def insert_fails(table, row):
            if table == "versions":
                raise OSError("database is locked")
            return real_insert(table, row)

        extra = self.src / "notes.md"
        extra.write_text("kept read-only by its author\n", encoding="utf-8")
        os.chmod(extra, stat.S_IREAD)
        failures = [mock.patch.object(workspace, "digest", digest_fails),
                    mock.patch.object(self.service.store, "insert", insert_fails)]
        for failure in failures:
            with self.subTest(failure=failure.attribute):
                (self.src / "SKILL.md").write_text(SKILL_MD + f"Change {failure.attribute}.\n", encoding="utf-8")
                with failure, self.assertRaises(ApiError):
                    self.ws.import_source(str(self.src))

                self.assertFalse((self.ws.root / self.skill["id"] / "v3").exists())
                self.assertEqual(self.numbers(), [1, 2])
        self.ws.import_source(str(self.src))
        self.assertEqual(self.numbers(), [1, 2, 3])

    def test_a_new_skill_whose_version_fails_leaves_no_folder(self):
        src = self.tmp / "src4" / "fresh"
        src.mkdir(parents=True)
        (src / "SKILL.md").write_text(SKILL_MD.replace("tidy", "fresh"), encoding="utf-8")

        with mock.patch.object(workspace, "digest", mock.Mock(side_effect=PermissionError("locked"))), \
                self.assertRaises(ApiError):
            self.ws.import_source(str(src))

        self.assertIsNone(self.service.store.one("SELECT id FROM skills WHERE name = 'fresh'"))
        self.assertEqual([p.name for p in self.ws.root.iterdir()], [self.skill["id"]])

    def test_one_skill_that_cannot_be_read_does_not_stop_the_others(self):
        src = self.tmp / "src6"
        for name in ("good", "bad"):
            (src / name).mkdir(parents=True)
            (src / name / "SKILL.md").write_text(SKILL_MD.replace("tidy", name), encoding="utf-8")
        real_copy = workspace.copy_skill

        def copy(src_dir, dest, claimed=False):
            if src_dir.name == "bad":
                raise PermissionError(13, "Access is denied")
            return real_copy(src_dir, dest, claimed)

        skipped = []
        with mock.patch.object(workspace, "copy_skill", copy):
            rows = self.ws.import_source(str(src), on_skip=lambda name, why: skipped.append((name, why)))

        self.assertEqual([r["name"] for r in rows], ["good"])
        self.assertEqual(len(skipped), 1)
        self.assertEqual(skipped[0][0], "bad")
        self.assertIn("Access is denied", skipped[0][1])
        self.assertIsNone(self.service.store.one("SELECT id FROM skills WHERE name = 'bad'"))

    def test_a_skill_too_large_to_copy_is_skipped_with_the_reason(self):
        src = self.tmp / "src7"
        for name, files in (("small", 1), ("huge", 4)):
            (src / name).mkdir(parents=True)
            (src / name / "SKILL.md").write_text(SKILL_MD.replace("tidy", name), encoding="utf-8")
            for i in range(files - 1):
                (src / name / f"part{i}.md").write_text("x", encoding="utf-8")

        skipped = []
        with mock.patch.object(workspace, "MAX_SKILL_FILES", 3):
            rows = self.ws.import_source(str(src), on_skip=lambda name, why: skipped.append((name, why)))

        self.assertEqual([r["name"] for r in rows], ["small"])
        self.assertEqual([n for n, _why in skipped], ["huge"])
        self.assertIn("too large", skipped[0][1])

    def test_a_made_skill_whose_version_fails_is_not_kept(self):
        made = self.tmp / "made" / "fresh"
        made.mkdir(parents=True)
        (made / "SKILL.md").write_text(SKILL_MD.replace("tidy", "fresh"), encoding="utf-8")

        with mock.patch.object(workspace, "digest", mock.Mock(side_effect=PermissionError("locked"))), \
                self.assertRaises(OSError):
            self.ws.create_made("fresh", made, "a skill", "maker:test", "")

        self.assertIsNone(self.service.store.one("SELECT id FROM skills WHERE name = 'fresh'"))
        self.assertEqual([p.name for p in self.ws.root.iterdir()], [self.skill["id"]])

    def test_an_unchanged_source_with_parts_the_copy_skips_adds_no_version(self):
        src = self.tmp / "src2" / "notes"
        src.mkdir(parents=True)
        (src / "SKILL.md").write_text(SKILL_MD.replace("tidy", "notes"), encoding="utf-8")
        (src / "R&D notes.md").write_text("not copied: cmd.exe would read the &", encoding="utf-8")
        if os.name == "nt":
            import _winapi
            outside = self.tmp / "outside"
            outside.mkdir()
            (outside / "secret.txt").write_text("not part of the skill", encoding="utf-8")
            _winapi.CreateJunction(str(outside), str(src / "docs"))
        skill = self.ws.import_source(str(src))[0]

        self.ws.import_source(str(src))
        self.ws.import_source(str(src))

        rows = self.service.store.all("SELECT number FROM versions WHERE skill_id = ?", skill["id"])
        self.assertEqual(len(rows), 1)


if __name__ == "__main__":
    unittest.main()
