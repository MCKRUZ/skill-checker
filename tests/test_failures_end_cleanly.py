"""An unexpected error in one step must not leave a skill showing "improving" or a workflow "running" until the
app restarts, and a settings change is applied whole or not at all."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from skillcheck.adapters import ALL_ADAPTERS
from skillcheck.service.api import Service
from skillcheck.service.jobs import Job
from skillcheck.service.makers import Maker, MakeRequest, MakeResult
from skillcheck.service.protocol import ApiError, Channel
from skillcheck.service.store import new_id

FAST_TOOLS = {"builtin-hygiene", "builtin-structure"}


class Sink:
    def write(self, text: str) -> None:
        pass

    def flush(self) -> None:
        pass


class CrashingMaker(Maker):
    id = "crasher"
    display = "crasher"

    def available(self):
        return True, ""

    def make(self, req: MakeRequest) -> MakeResult:
        raise OSError("disk full")


class FailuresEndCleanlyTest(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-fail-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.service = Service(Channel(Sink()), home=self.tmp / "home", makers=[CrashingMaker()])
        self.addCleanup(self.service.store.close)
        self.service.settings.update({"skip": [a.id for a in ALL_ADAPTERS if a.id not in FAST_TOOLS],
                                      "maker": "crasher"})
        self.skills = []
        for name in ("weak-one", "weak-two"):
            src = self.tmp / "src" / name
            src.mkdir(parents=True)
            (src / "SKILL.md").write_text("do stuff\n", encoding="utf-8")
            self.skills.append(self.service.workspace.import_source(str(src))[0])

    def job(self) -> Job:
        return Job(id=new_id("job"), kind="test", title="test", subject=self.skills[0]["id"],
                   channel=self.service.channel)

    def test_a_crashing_maker_does_not_leave_the_skill_improving(self):
        v1 = self.service.workspace.latest_version(self.skills[0]["id"])
        self.service.checks.run(self.job(), v1["id"])
        with self.assertRaises(OSError):
            self.service.improver.improve(self.job(), v1["id"], None, "")
        self.assertNotEqual(self.service.workspace.skill(self.skills[0]["id"])["stage"], "improving")
        make = self.service.improver.for_skill(self.skills[0]["id"])[0]
        self.assertEqual(make["status"], "error")

    def test_a_workflow_step_that_crashes_ends_that_skill_and_goes_on_to_the_next(self):
        rows = self.service.pipelines.run_many(self.job(), [s["id"] for s in self.skills], {})
        self.assertEqual([r["status"] for r in rows], ["error", "error"])
        self.assertIn("disk full", rows[0]["steps"][-1]["error"])
        for s in self.skills:
            self.assertNotIn(self.service.workspace.skill(s["id"])["stage"], ("improving", "checking"))

    def test_a_settings_change_with_one_bad_value_changes_nothing(self):
        before = self.service.settings.get("maker_timeout")
        with self.assertRaises(ApiError):
            self.service.settings.update({"maker_timeout": before + 60, "auto_install": "yes please"})
        self.assertEqual(self.service.settings.get("maker_timeout"), before)


if __name__ == "__main__":
    unittest.main()
