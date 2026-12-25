"""The Test tab's engine side: who may be tested, what is kept, and that nothing starts a paid run by itself."""
from __future__ import annotations

import io
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from skillcheck import plugin_eval, skillopt, waza
from skillcheck.adapters import ALL_ADAPTERS
from skillcheck.sandbox import box
from skillcheck.service import serve, trials
from skillcheck.service.api import Service
from skillcheck.service.jobs import Job
from skillcheck.service.protocol import ApiError, Channel
from skillcheck.service.recovery import recover
from skillcheck.service.store import Store
from skillcheck.skill_tasks import SkillTask, SkillTasks, TasksNotWritten

from tests.test_make_improve import FAST_TOOLS, GOOD_SKILL_MD, ScriptedMaker, Sink, touch_only

TASKS = SkillTasks((SkillTask("t01", "Do it", "Done", ("The answer is done",), True, "exam"),),
                   "Needs the internet.", 0.04)
SCORE = {"with": 1, "without": 0, "of": 1, "reading": "unclear", "tasks": [], "cost_usd": 0.4, "calls": 6,
         "duration_s": 5.0, "unfair": ""}


class TrialsBase(unittest.TestCase):
    """A service with one imported skill, and the paid tools replaced."""

    def setUp(self):
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-trials-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.service = Service(Channel(Sink()), home=self.tmp / "home", makers=[ScriptedMaker("toucher", touch_only)])
        self.addCleanup(self.service.store.close)
        self.service.settings.update({"skip": [a.id for a in ALL_ADAPTERS if a.id not in FAST_TOOLS],
                                      "maker": "toucher"})
        self.api = self.service.handlers()
        src = self.tmp / "src" / "weak-skill"
        src.mkdir(parents=True)
        (src / "SKILL.md").write_text(GOOD_SKILL_MD, encoding="utf-8")
        self.skill = self.service.workspace.import_source(str(src))[0]["id"]
        self.paid: list[str] = []
        self.score = self.fake(waza, "score", lambda *a, **k: self.paid.append("waza") or SCORE)
        self.improve = self.fake(skillopt, "improve", self._improve)
        self.writer = self.fake(trials, "write_tasks", lambda *a, **k: self.paid.append("write") or TASKS)
        self.fake(trials, "anthropic_key", lambda: "sk-test")
        self.fake(box, "available", lambda: (True, ""))

    def fake(self, where, name, what):
        patch = mock.patch.object(where, name, side_effect=what)
        self.addCleanup(patch.stop)
        return patch.start()

    def _improve(self, folder, tasks, **k):
        self.paid.append("skillopt")
        touch_only(folder)
        return skillopt.Outcome(True, "On 1 task the new version won.", 0.3)

    def done(self, view: dict) -> dict:
        self.service.jobs.wait_all(timeout=30)
        return next(j for j in self.service.jobs.list() if j["id"] == view["id"])

    def version(self) -> str:
        return self.service.workspace.latest_version(self.skill)["id"]

    def check(self) -> None:
        self.assertEqual(self.done(self.api["checks.start"]({"skill_id": self.skill}))["status"], "done")

    def verdict(self, verdict: str) -> None:
        self.service.store.update("checks", self.service.checks.latest_for_version(self.version())["id"],
                                  {"verdict": verdict})

    def ready(self) -> None:
        """Checked, passed, and with tasks."""
        self.check()
        self.verdict("PASS")
        self.done(self.api["trials.write_tasks"]({"skill_id": self.skill}))

    def look(self) -> dict:
        return self.api["trials.get"]({"skill_id": self.skill})


class TrialsTest(TrialsBase):
    def test_only_a_version_that_passed_may_be_tested_and_the_refusal_comes_at_once(self):
        self.ready()
        self.paid.clear()
        for verdict in ("REVIEW", "BLOCK", "INCOMPLETE"):
            self.verdict(verdict)
            for command, p in (("trials.score", {"version_id": self.version()}),
                               ("trials.improve", {"version_id": self.version()}),
                               ("trials.write_tasks", {"skill_id": self.skill})):
                with self.subTest(f"{command} {verdict}"), self.assertRaisesRegex(ApiError, "passed"):
                    self.api[command](p)
        self.assertEqual(self.paid, [])

    def test_an_unchecked_version_is_refused(self):
        with self.assertRaisesRegex(ApiError, "passed"):
            self.api["trials.score"]({"version_id": self.version()})

    def test_tasks_come_first_then_a_key_and_a_box(self):
        self.check()
        self.verdict("PASS")
        with self.assertRaisesRegex(ApiError, "test tasks"):
            self.api["trials.score"]({"version_id": self.version()})
        self.done(self.api["trials.write_tasks"]({"skill_id": self.skill}))
        with mock.patch.object(trials, "anthropic_key", lambda: ""), self.assertRaisesRegex(ApiError, "key"):
            self.api["trials.score"]({"version_id": self.version()})
        with mock.patch.object(box, "available", lambda: (False, "Docker isn't running")), \
                self.assertRaisesRegex(ApiError, "Docker isn't running"):
            self.api["trials.improve"]({"version_id": self.version()})

    def test_matched_variants_are_written_only_when_settings_say_so(self):
        self.ready()
        self.assertEqual(self.writer.call_args.kwargs, {"matched": False})
        self.service.settings.update({"matched_tasks": True})
        self.done(self.api["trials.write_tasks"]({"skill_id": self.skill}))
        self.assertEqual(self.writer.call_args.kwargs, {"matched": True})

    def test_the_tasks_can_be_read_before_anything_is_run(self):
        self.ready()
        seen = self.look()
        self.assertEqual(seen["tasks"]["tasks"][0]["prompt"], "Do it")
        self.assertEqual(seen["tasks"]["unfair"], "Needs the internet.")
        self.assertEqual(seen["runs"], [])
        self.assertEqual(self.paid, ["write"])

    def test_the_tasks_stay_the_same_for_every_version(self):
        self.ready()
        self.done(self.api["trials.improve"]({"version_id": self.version()}))
        self.assertEqual(self.look()["tasks"]["tasks"][0]["id"], "t01")
        self.assertEqual(self.paid.count("write"), 1)

    def test_a_score_is_kept_and_leaves_the_verdict_and_stage_alone(self):
        self.ready()
        before = self.service.workspace.skill(self.skill)["stage"]
        self.done(self.api["trials.score"]({"version_id": self.version()}))
        run = self.look()["runs"][0]
        self.assertEqual((run["status"], run["result"]["with"], run["version_id"], run["cost_usd"]),
                         ("done", 1, self.version(), 0.4))
        self.assertEqual(self.service.checks.latest_for_version(self.version())["verdict"], "PASS")
        self.assertEqual(self.service.workspace.skill(self.skill)["stage"], before)
        self.assertEqual(len(self.service.checks.for_version(self.version())), 1)

    def test_claude_code_can_do_the_test_instead_of_waza_and_the_run_says_which(self):
        self.ready()
        claude = self.fake(plugin_eval, "score", lambda *a, **k: self.paid.append("claude") or SCORE)
        self.done(self.api["trials.score"]({"version_id": self.version()}))
        self.done(self.api["trials.score"]({"version_id": self.version(), "tool": "claude"}))
        self.assertEqual(self.paid[-2:], ["waza", "claude"])
        self.assertEqual([r["tool"] for r in self.look()["runs"]], ["claude", "waza"])
        self.assertEqual(claude.call_args.kwargs["limit_usd"], self.service.settings.get("box_limit_usd"))

    def test_an_unknown_tool_is_refused_before_anything_runs(self):
        self.ready()
        self.paid.clear()
        with self.assertRaisesRegex(ApiError, "tool"):
            self.api["trials.score"]({"version_id": self.version(), "tool": "harbor"})
        self.assertEqual(self.paid, [])

    def test_the_spending_limit_in_settings_is_the_one_used(self):
        self.ready()
        self.service.settings.update({"box_limit_usd": 0.75})
        self.done(self.api["trials.score"]({"version_id": self.version()}))
        self.done(self.api["trials.improve"]({"version_id": self.version()}))
        self.assertEqual(self.score.call_args.kwargs["limit_usd"], 0.75)
        self.assertEqual(self.improve.call_args.kwargs["limit_usd"], 0.75)

    def test_a_failed_run_is_kept_as_failed_with_its_reason(self):
        self.ready()
        self.score.side_effect = box.BoxError("waza was stopped (it cost $0.40)")
        self.assertEqual(self.done(self.api["trials.score"]({"version_id": self.version()}))["status"], "error")
        run = self.look()["runs"][0]
        self.assertEqual((run["status"], run["error"], run["result"]),
                         ("error", "waza was stopped (it cost $0.40)", None))

    def test_a_run_that_failed_or_was_cancelled_still_shows_what_it_cost(self):
        self.ready()
        for text, status in (("Cancelled (it cost $1.50 for 9 AI calls)", "cancelled"), ("thrown out", "error")):
            self.score.side_effect = self.improve.side_effect = box.BoxError(text, 1.5)
            with self.subTest(status):
                self.done(self.api["trials.improve"]({"version_id": self.version()}))
                makes = [(m["status"], m["error"], m["cost_usd"]) for m in self.service.improver.for_skill(self.skill)]
                self.assertIn((status, text, 1.5), makes)
                self.done(self.api["trials.score"]({"version_id": self.version()}))
                self.assertEqual(self.look()["runs"][0]["cost_usd"], 1.5)

    def test_cancelling_the_task_writer_keeps_the_tasks_it_would_have_replaced(self):
        self.ready()
        before, steps = self.look()["tasks"], []

        def cancelled(_folder, _name, _key, cancel, model, **_kwargs):
            cancel.set()
            raise TasksNotWritten("Cancelled (about $0.12 was spent)", final=True)

        with mock.patch.object(trials, "write_tasks", side_effect=cancelled), \
                mock.patch.object(Job, "step", lambda _job, text, **_: steps.append(text)):
            job = self.done(self.api["trials.write_tasks"]({"skill_id": self.skill}))
        self.assertEqual((job["status"], self.look()["tasks"]), ("cancelled", before))
        self.assertIn("Cancelled (about $0.12 was spent)", steps)

    def test_a_run_shows_up_as_soon_as_it_starts(self):
        self.ready()
        told, seen = [], []
        self.score.side_effect = lambda *a, **k: seen.append((self.look()["runs"][0]["status"], list(told))) or SCORE
        with mock.patch.object(Job, "emit", lambda _job, event, data=None: told.append(event)):
            self.done(self.api["trials.score"]({"version_id": self.version()}))
        self.assertEqual(seen[0][0], "running")
        self.assertIn("skill.changed", seen[0][1])

    def test_failing_to_write_tasks_keeps_the_old_ones(self):
        self.ready()
        with mock.patch.object(trials, "write_tasks", side_effect=TasksNotWritten("no credit")):
            job = self.done(self.api["trials.write_tasks"]({"skill_id": self.skill}))
        self.assertEqual((job["status"], job["error"]), ("error", "no credit"))
        self.assertIsNotNone(self.look()["tasks"])

    def test_skillopt_makes_a_new_version_that_is_checked_again(self):
        self.ready()
        first = self.version()
        self.assertEqual(self.done(self.api["trials.improve"]({"version_id": first}))["status"], "done")
        latest = self.service.workspace.latest_version(self.skill)
        self.assertEqual((latest["parent_id"], latest["created_by"]), (first, "skillopt"))
        self.assertIsNotNone(self.service.checks.latest_for_version(latest["id"]))
        self.assertEqual(self.service.improver.for_skill(self.skill)[0]["maker"], "skillopt")

    def test_a_skillopt_failure_makes_no_version(self):
        self.ready()
        self.improve.side_effect = box.BoxError("thrown out")
        self.assertEqual(self.done(self.api["trials.improve"]({"version_id": self.version()}))["status"], "error")
        self.assertEqual(self.service.workspace.latest_version(self.skill)["number"], 1)

    def test_nothing_automatic_can_start_either_tool(self):
        """Checks, Improve, the re-check after it, and the workflow, with every setting that could reach them."""
        self.ready()
        self.paid.clear()
        self.verdict("REVIEW")
        self.done(self.api["improve.start"]({"skill_id": self.skill}))
        self.done(self.api["pipeline.start"]({"skill_ids": [self.skill]}))
        self.done(self.api["checks.start"]({"skill_id": self.skill, "options": {"live": True, "only": ["waza"]}}))
        self.assertEqual(self.paid, [])
        self.assertNotIn("skillopt", [m["id"] for m in self.api["makers.list"]({})])
        with self.assertRaisesRegex(ApiError, "No such maker"):
            self.api["improve.start"]({"skill_id": self.skill, "maker": "skillopt"})
        self.service.settings.update({"maker": "skillopt"})
        with self.assertRaises(ApiError):
            self.api["improve.start"]({"skill_id": self.skill})

    def test_the_box_says_whether_it_can_be_built(self):
        for why, can in ((box.NOT_BUILT, True), ("Docker isn't running", False)):
            with mock.patch.object(box, "available", lambda why=why: (False, why)):
                self.assertEqual(self.api["box.status"]({}), {"ready": False, "why": why, "can_build": can})
        self.assertEqual(self.api["box.status"]({})["ready"], True)

    def test_building_the_box_is_a_job_and_a_failure_says_why(self):
        with mock.patch.object(box, "build") as build:
            self.assertEqual(self.done(self.api["box.build"]({}))["status"], "done")
            build.side_effect = box.BoxError("no disk space")
            self.assertEqual(self.done(self.api["box.build"]({}))["error"], "no disk space")

    def test_a_run_cut_off_by_a_restart_is_not_left_running(self):
        self.ready()
        self.service.store.insert("trials", {"id": "tr_x", "version_id": self.version(), "status": "running",
                                             "started_at": "2026-12-18T10:00:00-05:00"})
        recover(self.service.store, self.service.workspace)
        self.assertEqual(self.look()["runs"][0]["status"], "error")

    def test_runs_kept_before_there_was_a_choice_of_tool_were_waza(self):
        path = self.tmp / "old" / "app.db"
        path.parent.mkdir()
        old = sqlite3.connect(str(path))
        old.execute("CREATE TABLE trials (id TEXT PRIMARY KEY, version_id TEXT NOT NULL, status TEXT NOT NULL, "
                    "result_json TEXT, error TEXT NOT NULL DEFAULT '', cost_usd REAL, started_at TEXT NOT NULL, "
                    "finished_at TEXT)")
        old.execute("INSERT INTO trials (id, version_id, status, started_at) VALUES ('tr1', 'v1', 'done', 'then')")
        old.commit()
        old.close()
        store = Store(path)
        self.addCleanup(store.close)
        self.assertEqual("waza", store.one("SELECT tool FROM trials WHERE id = 'tr1'")["tool"])

    def test_removing_the_skill_removes_its_tasks_and_scores(self):
        self.ready()
        self.done(self.api["trials.score"]({"version_id": self.version()}))
        self.service.workspace.remove(self.skill)
        for table in ("skill_tasks", "trials"):
            self.assertEqual(self.service.store.all(f"SELECT * FROM {table}"), [])


class StartUpTest(unittest.TestCase):
    def test_the_app_clears_what_a_crash_left_in_docker(self):
        swept, home = threading.Event(), tempfile.mkdtemp(prefix="skillcheck-serve-")
        self.addCleanup(shutil.rmtree, home, True)

        class Patient(io.StringIO):
            def __iter__(self):              # the app stays open until the sweep has had its turn
                swept.wait(10)
                return iter(())

        with mock.patch.object(box, "sweep", swept.set), mock.patch.object(sys, "stdin", Patient()), \
                mock.patch.object(sys, "stdout", io.StringIO()), mock.patch.object(sys, "stderr", io.StringIO()), \
                mock.patch.dict(os.environ, {"SKILLCHECK_HOME": home}), mock.patch.object(serve, "stop_all_children"):
            self.assertEqual(serve.main(), 0)
        self.assertTrue(swept.is_set())


if __name__ == "__main__":
    unittest.main()
