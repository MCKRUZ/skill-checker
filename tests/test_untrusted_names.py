"""Names inside an imported skill are chosen by whoever wrote it. Copying a skill must not follow links out of
it, and names that cmd.exe would read as commands must never reach a batch file."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skillcheck.adapters.quality import skillevaluator_launch
from skillcheck.runner import _prepare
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

    def test_a_copy_never_lands_in_an_existing_folder_unless_the_caller_claimed_it(self):
        # Two writers picking the same new version folder must not both copy into it.
        taken = self.tmp / "v2" / "tidy"
        taken.mkdir(parents=True)
        with self.assertRaises(FileExistsError):
            copy_skill(self.src, taken)
        copy_skill(self.src, taken, claimed=True)
        self.assertTrue((taken / "SKILL.md").is_file())

    def test_the_workspace_folder_name_has_no_cmd_syntax(self):
        self.assertEqual(safe_folder_name("R&D^skill%x!"), "R_D_skill_x_")
        self.assertEqual(safe_folder_name("pdf-forms"), "pdf-forms")


class SkillEvaluatorShimTest(unittest.TestCase):
    """SkillEvaluator finds the batch shims two ways: its *_PATH overrides, and the shim folder on PATH (for a
    scanner not installed beside it). Neither may reach it for a skill with names cmd.exe would execute."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-se-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.shims = self.tmp / "shims"
        self.shims.mkdir()
        for name in ("bandit", "semgrep", "skillspector"):
            (self.shims / f"{name}.cmd").write_text("@echo off\r\n", encoding="utf-8")
        for target in ("skillcheck.runner.shim_dir", "skillcheck.adapters.quality.shim_dir"):
            patcher = mock.patch(target, return_value=self.shims)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _skill(self, folder: str, extra: str | None = None) -> str:
        d = self.tmp / folder
        d.mkdir()
        (d / "SKILL.md").write_text(SKILL_MD, encoding="utf-8")
        if extra:
            (d / extra).write_text("x", encoding="utf-8")
        return str(d)

    def _child_env(self, skill_dir: str) -> dict:
        _cmd, env = _prepare(["skillevaluator", "tier1", skill_dir], **skillevaluator_launch(skill_dir))
        return env

    @unittest.skipUnless(os.name == "nt", "the shims are Windows batch files")
    def test_no_batch_shims_reach_skillevaluator_for_a_skill_whose_names_cmd_would_execute(self):
        for skill_dir in (self._skill("evil&calc"), self._skill("tidy", "x%PATH%.md")):
            env = self._child_env(skill_dir)
            self.assertNotIn(str(self.shims), env["PATH"].split(os.pathsep), skill_dir)
            self.assertFalse([k for k in env if k.startswith("SKILLEVALUATOR_")], skill_dir)

    @unittest.skipUnless(os.name == "nt", "the shims are Windows batch files")
    def test_a_safe_skill_still_gets_the_shims(self):
        env = self._child_env(self._skill("pdf-forms"))
        self.assertEqual(env["PATH"].split(os.pathsep)[0], str(self.shims))
        self.assertEqual(env["SKILLEVALUATOR_SKILLSPECTOR_PATH"], str(self.shims / "skillspector.cmd"))


if __name__ == "__main__":
    unittest.main()
