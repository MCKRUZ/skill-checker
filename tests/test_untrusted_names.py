"""Names inside an imported skill are chosen by whoever wrote it. Copying a skill must not follow links out of
it, and names that cmd.exe would read as commands must never reach a batch file."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from skillcheck.adapters.quality import skillevaluator_env
from skillcheck.service.workspace import copy_skill, safe_folder_name

SKILL_MD = "---\nname: tidy\ndescription: Tidies lists.\n---\nSort the list.\n"


class CopySkillTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-names-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.src = self.tmp / "src" / "tidy"
        self.src.mkdir(parents=True)
        (self.src / "SKILL.md").write_text(SKILL_MD, encoding="utf-8")

    @unittest.skipUnless(os.name == "nt", "junctions are a Windows feature")
    def test_a_junction_out_of_the_skill_is_not_followed(self):
        import _winapi
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_text("not part of the skill", encoding="utf-8")
        _winapi.CreateJunction(str(outside), str(self.src / "docs"))

        skipped = copy_skill(self.src, self.tmp / "copy")

        self.assertFalse((self.tmp / "copy" / "docs").exists())
        self.assertIn("docs", skipped)

    def test_names_with_cmd_syntax_are_not_copied(self):
        (self.src / "R&D notes.md").write_text("x", encoding="utf-8")
        (self.src / "100%").mkdir()
        (self.src / "100%" / "a.md").write_text("x", encoding="utf-8")
        (self.src / "fine (v2).md").write_text("x", encoding="utf-8")

        skipped = copy_skill(self.src, self.tmp / "copy")

        copied = sorted(p.relative_to(self.tmp / "copy").as_posix() for p in (self.tmp / "copy").rglob("*"))
        self.assertEqual(copied, ["SKILL.md", "fine (v2).md"])
        self.assertEqual(sorted(skipped), ["100%", "R&D notes.md"])

    def test_the_workspace_folder_name_has_no_cmd_syntax(self):
        self.assertEqual(safe_folder_name("R&D^skill%x!"), "R_D_skill_x_")
        self.assertEqual(safe_folder_name("pdf-forms"), "pdf-forms")


class SkillEvaluatorShimTest(unittest.TestCase):
    def test_no_batch_shims_for_a_skill_whose_names_cmd_would_execute(self):
        tmp = Path(tempfile.mkdtemp(prefix="skillcheck-se-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        bad = tmp / "evil&calc"
        bad.mkdir()
        (bad / "SKILL.md").write_text(SKILL_MD, encoding="utf-8")
        good = tmp / "tidy"
        good.mkdir()
        (good / "SKILL.md").write_text(SKILL_MD, encoding="utf-8")
        (good / "x%PATH%.md").write_text("x", encoding="utf-8")

        self.assertEqual(skillevaluator_env(str(bad)), {})
        self.assertEqual(skillevaluator_env(str(good)), {})


if __name__ == "__main__":
    unittest.main()
