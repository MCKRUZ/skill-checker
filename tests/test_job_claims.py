"""Only one job works on a skill at a time: a second check, improve, workflow, install or removal is refused
while a job holds it (two jobs would fight over its stage and versions)."""
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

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
        src = tmp / "src" / "s1"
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
        }
        for method, params in calls.items():
            with self.subTest(method=method), self.assertRaises(ApiError) as ctx:
                h[method](params)
            self.assertRegex(str(ctx.exception), "(?i)job")

    def test_the_skill_is_free_again_when_the_job_ends(self):
        self.release.set()
        self.service.jobs.wait_all()
        self.assertFalse(self.service.jobs.busy(self.skill_id))


if __name__ == "__main__":
    unittest.main()
