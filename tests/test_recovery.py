"""When the engine stops mid-job (closed window, crash, restart), nothing may stay 'running' forever."""
import shutil
import tempfile
import unittest
from pathlib import Path

from skillcheck.service.api import Service
from skillcheck.service.protocol import Channel
from skillcheck.service.store import new_id, now


class Sink:
    def write(self, text: str) -> None:
        pass

    def flush(self) -> None:
        pass


class RecoveryTest(unittest.TestCase):
    def test_a_restarted_engine_settles_everything_the_old_one_left_running(self):
        tmp = Path(tempfile.mkdtemp(prefix="skillcheck-recover-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        home = tmp / "home"
        src = tmp / "src" / "s1"
        src.mkdir(parents=True)
        (src / "SKILL.md").write_text("---\nname: s1\ndescription: d\n---\nbody\n", encoding="utf-8")

        old = Service(Channel(Sink()), home=home, makers=[])
        skill = old.workspace.import_source(str(src))[0]
        version = old.workspace.latest_version(skill["id"])
        done = new_id("chk")
        old.store.insert("checks", {"id": done, "version_id": version["id"], "status": "done", "verdict": "REVIEW",
                                    "report_dir": "", "started_at": "2026-01-01T00:00:00+00:00",
                                    "finished_at": now()})
        old.store.insert("checks", {"id": new_id("chk"), "version_id": version["id"], "status": "running",
                                    "report_dir": "", "started_at": now()})
        old.store.insert("makes", {"id": new_id("mk"), "skill_id": skill["id"], "maker": "m", "mode": "improve",
                                   "status": "running", "job_id": "job_x", "started_at": now()})
        old.store.insert("pipelines", {"id": new_id("pl"), "skill_id": skill["id"], "status": "running",
                                       "policy": {}, "steps": [], "started_at": now()})
        old.store.update("skills", skill["id"], {"stage": "improving"})
        scratch = old.workspace.root / skill["id"] / "scratch" / "improve-x" / "s1"
        scratch.mkdir(parents=True)
        old.store.close()

        new = Service(Channel(Sink()), home=home, makers=[])
        self.addCleanup(new.store.close)
        for table in ("checks", "makes", "pipelines"):
            self.assertEqual(new.store.all(f"SELECT * FROM {table} WHERE status = 'running'"), [], table)
        self.assertEqual(new.workspace.skill(skill["id"])["stage"], "needs_review")
        self.assertEqual(new.store.one("SELECT status FROM checks WHERE id = ?", done)["status"], "done")
        self.assertFalse(scratch.exists())


if __name__ == "__main__":
    unittest.main()
