"""Install approved: only checked versions install, BLOCK never does, and nothing in the skills folder is deleted.
Every test installs into a temporary folder, never the user's real skills folder."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from skillcheck.adapters import ALL_ADAPTERS
from skillcheck.service.api import Service
from skillcheck.service.jobs import Job
from skillcheck.service.protocol import ApiError, Channel
from skillcheck.service.store import new_id

FAST_TOOLS = {"builtin-hygiene", "builtin-structure"}
SKILL_MD = "---\nname: tidy\ndescription: Tidies lists. Use when asked to tidy a list.\n---\nSort and dedupe.\n"


class Sink:
    def write(self, text: str) -> None:
        pass

    def flush(self) -> None:
        pass


class InstallsTest(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-install-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "agent-skills"
        self.service = Service(Channel(Sink()), home=self.tmp / "home", makers=[])
        self.addCleanup(self.service.store.close)
        self.service.settings.update({"install_root": str(self.root),
                                      "skip": [a.id for a in ALL_ADAPTERS if a.id not in FAST_TOOLS]})
        self.assertEqual(self.service.installs.root(), self.root)
        self.src = self.tmp / "src" / "tidy"
        self.src.mkdir(parents=True)
        (self.src / "SKILL.md").write_text(SKILL_MD, encoding="utf-8")
        self.skill = self.service.workspace.import_source(str(self.src))[0]
        self.version = self.service.workspace.latest_version(self.skill["id"])

    def job(self) -> Job:
        return Job(id=new_id("job"), kind="test", title="test", subject=self.skill["id"],
                   channel=self.service.channel)

    def checked(self, verdict: str, version: dict | None = None) -> dict:
        version = version or self.version
        check = self.service.checks.run(self.job(), version["id"])
        return self.service.store.update("checks", check["id"], {"verdict": verdict})

    def target(self) -> Path:
        return self.root / "tidy"

    def test_a_passing_version_installs(self):
        self.checked("PASS")
        row = self.service.installs.install(self.version["id"])
        self.assertEqual((self.target() / "SKILL.md").read_text(encoding="utf-8"), SKILL_MD)
        self.assertEqual(row["verdict"], "PASS")
        self.assertEqual(self.service.workspace.skill(self.skill["id"])["stage"], "installed")
        listed = self.service.installs.list()
        self.assertEqual([m["id"] for m in listed["managed"]], [row["id"]])
        self.assertFalse(listed["managed"][0]["modified"])

    def test_unchecked_and_blocked_versions_never_install(self):
        with self.assertRaises(ApiError):
            self.service.installs.install(self.version["id"], override=True)
        self.checked("BLOCK")
        with self.assertRaises(ApiError):
            self.service.installs.install(self.version["id"], override=True)
        self.assertFalse(self.target().exists())

    def test_review_needs_an_explicit_override(self):
        self.checked("REVIEW")
        self.assertEqual(self.service.installs.preview(self.version["id"])["allowed"], "override")
        with self.assertRaises(ApiError):
            self.service.installs.install(self.version["id"])
        self.service.installs.install(self.version["id"], override=True)
        self.assertTrue((self.target() / "SKILL.md").is_file())

    def test_an_existing_folder_is_backed_up_and_restored_not_deleted(self):
        self.target().mkdir(parents=True)
        (self.target() / "SKILL.md").write_text("the user's own tidy skill\n", encoding="utf-8")
        self.checked("PASS")
        plan = self.service.installs.preview(self.version["id"])
        self.assertTrue(plan["replaces_other"])
        self.assertEqual(plan["changes"]["changed"], ["SKILL.md"])
        row = self.service.installs.install(self.version["id"])
        self.assertEqual((Path(row["backup_path"]) / "SKILL.md").read_text(encoding="utf-8"),
                         "the user's own tidy skill\n")
        result = self.service.installs.uninstall(row["id"])
        self.assertEqual((self.target() / "SKILL.md").read_text(encoding="utf-8"), "the user's own tidy skill\n")
        self.assertEqual((Path(result["moved_to"]) / "SKILL.md").read_text(encoding="utf-8"), SKILL_MD)
        self.assertEqual(self.service.workspace.skill(self.skill["id"])["stage"], "approved")

    def test_installing_a_newer_version_replaces_ours_and_uninstall_brings_the_old_one_back(self):
        self.checked("PASS")
        first = self.service.installs.install(self.version["id"])
        (self.src / "SKILL.md").write_text(SKILL_MD + "Keep the original order when asked.\n", encoding="utf-8")
        self.service.workspace.import_source(str(self.src))
        v2 = self.service.workspace.latest_version(self.skill["id"])
        self.checked("PASS", v2)
        self.assertEqual(self.service.installs.preview(v2["id"])["replaces_install"]["id"], first["id"])
        second = self.service.installs.install(v2["id"])
        self.assertIn("original order", (self.target() / "SKILL.md").read_text(encoding="utf-8"))
        self.assertEqual([m["id"] for m in self.service.installs.list()["managed"]], [second["id"]])
        self.service.installs.uninstall(second["id"])
        self.assertEqual((self.target() / "SKILL.md").read_text(encoding="utf-8"), SKILL_MD)

    def test_list_shows_other_skills_in_the_folder(self):
        (self.root / "someone-elses").mkdir(parents=True)
        self.assertEqual(self.service.installs.list()["others"], ["someone-elses"])

    def test_workflow_installs_a_passing_skill_when_auto_install_is_on(self):
        real_run = self.service.checks.run

        def passing_run(job, version_id, overrides=None):
            row = real_run(job, version_id, overrides)
            return self.service.store.update("checks", row["id"], {"verdict": "PASS"})

        self.service.checks.run = passing_run
        row = self.service.pipelines.run_many(self.job(), [self.skill["id"]], {"auto_install": True})[0]
        self.assertEqual(row["status"], "approved")
        self.assertEqual(row["steps"][-1]["kind"], "install")
        self.assertTrue((self.target() / "SKILL.md").is_file())

    def test_workflow_does_not_install_by_default(self):
        self.assertFalse(self.service.settings.get("auto_install"))


if __name__ == "__main__":
    unittest.main()
