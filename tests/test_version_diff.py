"""What changed between two versions of a skill: the reviewer of an improve needs to see exactly what the maker
rewrote before installing it."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from skillcheck.service.api import Service
from skillcheck.service.diffs import diff_folders
from skillcheck.service.protocol import ApiError, Channel

SKILL_MD = "---\nname: tidy\ndescription: Tidies lists.\n---\nSort the list.\nDrop duplicates.\n"


class Sink:
    def write(self, text: str) -> None:
        pass

    def flush(self) -> None:
        pass


def write(folder: Path, files: dict[str, str | bytes]) -> Path:
    for rel, body in files.items():
        f = folder / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(body, bytes):
            f.write_bytes(body)
        else:
            f.write_text(body, encoding="utf-8")
    return folder


class DiffFoldersTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-diff-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_lists_added_removed_and_changed_files_with_their_lines(self):
        old = write(self.tmp / "old", {"SKILL.md": SKILL_MD, "notes.md": "old notes\n", "same.txt": "x\n"})
        new = write(self.tmp / "new", {"SKILL.md": SKILL_MD.replace("Sort the list.", "Sort the list A-Z."),
                                       "scripts/run.py": "print('hi')\n", "same.txt": "x\n"})

        d = diff_folders(old, new)

        by_path = {f["path"]: f for f in d["files"]}
        self.assertEqual(set(by_path), {"SKILL.md", "notes.md", "scripts/run.py"})
        self.assertEqual(by_path["notes.md"]["status"], "removed")
        self.assertEqual(by_path["scripts/run.py"]["status"], "added")
        changed = by_path["SKILL.md"]
        self.assertEqual((changed["status"], changed["added"], changed["removed"]), ("changed", 1, 1))
        self.assertIn("-Sort the list.", changed["diff"])
        self.assertIn("+Sort the list A-Z.", changed["diff"])
        self.assertEqual(d["summary"], {"added": 1, "removed": 1, "changed": 1})

    def test_binary_files_are_reported_without_a_text_diff(self):
        old = write(self.tmp / "old", {"logo.png": b"\x89PNG\0\0\1"})
        new = write(self.tmp / "new", {"logo.png": b"\x89PNG\0\0\2"})

        (f,) = diff_folders(old, new)["files"]

        self.assertEqual((f["status"], f["binary"], f["diff"]), ("changed", True, ""))

    def test_line_ending_changes_do_not_hide_the_real_edit(self):
        old = write(self.tmp / "old", {"SKILL.md": SKILL_MD.encode()})
        new = write(self.tmp / "new", {"SKILL.md": (SKILL_MD + "One more rule.\n").replace("\n", "\r\n").encode()})

        (f,) = diff_folders(old, new)["files"]

        self.assertEqual((f["added"], f["removed"], f["line_endings_changed"]), (1, 0, True))
        self.assertIn("+One more rule.", f["diff"])
        self.assertNotIn("-Sort the list.", f["diff"])

    def test_a_file_whose_only_change_is_line_endings_says_so(self):
        old = write(self.tmp / "old", {"SKILL.md": SKILL_MD.encode()})
        new = write(self.tmp / "new", {"SKILL.md": SKILL_MD.replace("\n", "\r\n").encode()})

        (f,) = diff_folders(old, new)["files"]

        self.assertEqual((f["status"], f["added"], f["removed"], f["diff"]), ("changed", 0, 0, ""))
        self.assertTrue(f["line_endings_changed"])

    def test_identical_folders_have_no_changes(self):
        old = write(self.tmp / "old", {"SKILL.md": SKILL_MD})
        new = write(self.tmp / "new", {"SKILL.md": SKILL_MD})
        self.assertEqual(diff_folders(old, new)["files"], [])


class VersionsDiffApiTest(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-diff-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.service = Service(Channel(Sink()), home=self.tmp / "home", makers=[])
        self.addCleanup(self.service.store.close)
        ws = self.service.workspace
        self.skill = ws.import_source(str(write(self.tmp / "src" / "tidy", {"SKILL.md": SKILL_MD})))[0]
        self.v1 = ws.latest_version(self.skill["id"])
        improved = write(self.tmp / "improved" / "tidy", {"SKILL.md": SKILL_MD + "Keep the original order.\n"})
        self.v2 = ws.add_version(self.skill["id"], improved, "maker:test", parent_id=self.v1["id"])

    def test_a_version_is_compared_with_its_parent_by_default(self):
        d = self.service.versions_diff({"version_id": self.v2["id"]})

        self.assertEqual((d["base_id"], d["version_id"]), (self.v1["id"], self.v2["id"]))
        (f,) = d["files"]
        self.assertEqual((f["path"], f["added"], f["removed"]), ("SKILL.md", 1, 0))

    def test_the_first_version_has_nothing_to_compare_with(self):
        with self.assertRaises(ApiError):
            self.service.versions_diff({"version_id": self.v1["id"]})

    def test_versions_of_different_skills_are_not_compared(self):
        other = self.service.workspace.import_source(
            str(write(self.tmp / "src2" / "other", {"SKILL.md": SKILL_MD.replace("tidy", "other")})))[0]
        other_v = self.service.workspace.latest_version(other["id"])
        with self.assertRaises(ApiError):
            self.service.versions_diff({"version_id": self.v2["id"], "base_id": other_v["id"]})

    def test_the_diff_is_reachable_through_the_protocol(self):
        self.assertIn("versions.diff", self.service.handlers())


if __name__ == "__main__":
    unittest.main()
