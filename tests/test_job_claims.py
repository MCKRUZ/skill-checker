"""Only one job works on a skill at a time: a second check, improve, workflow, install or removal is refused
while a job holds it (two jobs would fight over its stage and versions)."""
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path

from unittest import mock

from skillcheck.service import workspace
from skillcheck.service.api import Service
from skillcheck.service.protocol import ApiError, Channel


class Sink:
    def write(self, text: str) -> None:
        pass

    def flush(self) -> None:
        pass


class JobClaimsTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="skillcheck-claims-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        self.src = src = tmp / "src" / "s1"
        src.mkdir(parents=True)
        (src / "SKILL.md").write_text("---\nname: s1\ndescription: d\n---\nbody\n", encoding="utf-8")
        self.service = Service(Channel(Sink()), home=tmp / "home", makers=[])
        self.addCleanup(self.service.store.close)
        self.service.settings.update({"install_root": str(tmp / "agent-skills")})
        self.skill_id = self.service.workspace.import_source(str(src))[0]["id"]
        self.release = threading.Event()
        self.addCleanup(self.release.set)
        self.service.jobs.start("pipeline", "holding", self.skill_id, lambda job: self.release.wait(10),
                                claims=[self.skill_id])

    def fake_install(self) -> str:
        version = self.service.workspace.latest_version(self.skill_id)
        row = self.service.store.insert("installs", {
            "id": "in_test", "skill_id": self.skill_id, "version_id": version["id"],
            "target_path": str(Path(tempfile.gettempdir()) / "skillcheck-never-there" / "tidy"), "backup_path": "",
            "verdict": "PASS", "digest": "x", "installed_at": "2026-12-14T00:00:00"})
        return row["id"]

    def test_every_entry_point_refuses_a_skill_another_job_holds(self):
        h = self.service.handlers()
        calls = {
            "checks.start": {"skill_id": self.skill_id},
            "improve.start": {"skill_id": self.skill_id},
            "pipeline.start": {"skill_ids": [self.skill_id]},
            "skills.remove": {"skill_id": self.skill_id},
            "installs.apply": {"skill_id": self.skill_id, "override": True},
            "installs.uninstall": {"install_id": self.fake_install()},
            "trials.write_tasks": {"skill_id": self.skill_id},
            "trials.score": {"version_id": self.service.workspace.latest_version(self.skill_id)["id"]},
            "trials.improve": {"version_id": self.service.workspace.latest_version(self.skill_id)["id"]},
        }
        for method, params in calls.items():
            with self.subTest(method=method), self.assertRaises(ApiError) as ctx:
                h[method](params)
            self.assertRegex(str(ctx.exception), "(?i)job")

    def finished(self, job_id: str) -> dict:
        deadline = time.time() + 5
        while self.service.jobs.get(job_id).status == "running" and time.time() < deadline:
            time.sleep(0.02)
        return self.service.jobs.get(job_id).view()

    def test_a_re_import_waits_for_the_job_that_holds_the_skill(self):
        # A changed source would add a version while another job is adding one too.
        (self.src / "SKILL.md").write_text("---\nname: s1\ndescription: d\n---\nnew upstream body\n",
                                           encoding="utf-8")
        job = self.finished(self.service.handlers()["skills.import"]({"source": str(self.src)})["id"])

        self.assertEqual(job["status"], "error")
        self.assertRegex(job["error"], "(?i)job")
        rows = self.service.store.all("SELECT id FROM versions WHERE skill_id = ?", self.skill_id)
        self.assertEqual(len(rows), 1)

    def test_re_importing_an_unchanged_skill_is_not_blocked_by_its_job(self):
        # Only a skill the import would change needs claiming; the rest of a library import must still work.
        job = self.finished(self.service.handlers()["skills.import"]({"source": str(self.src)})["id"])
        self.assertEqual(job["status"], "done", job["error"])

    def test_two_imports_of_one_source_never_run_at_once(self):
        other = self.src.parent / "s2"
        other.mkdir()
        (other / "SKILL.md").write_text("---\nname: s2\ndescription: d\n---\nbody\n", encoding="utf-8")
        release = threading.Event()
        self.addCleanup(release.set)
        real_copy = workspace.copy_skill

        def slow_copy(*args, **kwargs):
            release.wait(5)
            return real_copy(*args, **kwargs)

        h = self.service.handlers()
        with mock.patch.object(workspace, "copy_skill", slow_copy):
            first = h["skills.import"]({"source": str(other)})["id"]
            time.sleep(0.3)
            second = h["skills.import"]({"source": str(other)})["id"]
            time.sleep(0.3)
            # The second waits its turn: imports share downloaded repositories, so they run one at a time.
            self.assertEqual(self.service.jobs.get(second).status, "running")
            release.set()
            first_view, second_view = self.finished(first), self.finished(second)

        self.assertEqual(first_view["status"], "done", first_view["error"])
        self.assertEqual(second_view["status"], "done", second_view["error"])
        rows = self.service.store.all("SELECT id FROM skills WHERE name = 's2'")
        self.assertEqual(len(rows), 1)

    def test_the_skill_is_free_again_when_the_job_ends(self):
        self.release.set()
        self.service.jobs.wait_all()
        self.assertFalse(self.service.jobs.busy(self.skill_id))


if __name__ == "__main__":
    unittest.main()
