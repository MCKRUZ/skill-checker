"""SkillOpt's rounds inside the sealed box: each starts from the best version so far, is kept only if the gate tasks go
better, and the rounds stop early when they stop helping or when another would leave too little money for the exam."""
from __future__ import annotations

import json
import math
import os
import pathlib
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
from unittest import mock

from skillcheck.sandbox import rounds
from skillcheck.sandbox.rounds import Budget, RoundFailed, improvement_anchor, patience_exhausted
import test_sandbox_relay as relay_tests
import test_trials_tools as tools
from skillcheck import skillopt
from skillcheck.sandbox import box, relay
from test_sandbox_relay import TOKEN, FakeClaude, streamed

NAN = float("nan")


class StopRulesTest(unittest.TestCase):
    """Ported from acumen's training.py, so its meaning is kept: small gains don't reset patience, gains that add up do."""

    def test_the_anchor_moves_only_on_a_gain_bigger_than_the_least_that_counts(self):
        self.assertEqual(improvement_anchor([0.5, 0.6, 0.6]), 1)
        self.assertEqual(improvement_anchor([0.5, 0.52, 0.56], min_delta=0.05), 2)
        self.assertEqual(improvement_anchor([0.5, 0.52, 0.54], min_delta=0.05), 0)
        self.assertEqual(improvement_anchor([NAN, 0.4, NAN]), 1)
        self.assertIsNone(improvement_anchor([NAN, NAN]))

    def test_patience_runs_out_after_that_many_rounds_without_a_gain(self):
        self.assertFalse(patience_exhausted([0.5, 0.4], 2))
        self.assertTrue(patience_exhausted([0.5, 0.4, 0.5], 2))
        self.assertTrue(patience_exhausted([0.5, NAN, NAN], 2), "a round with no score still uses up patience")
        self.assertFalse(patience_exhausted([0.5, 0.4, 0.6], 2))


class Plan:
    """Stands in for SkillOpt and the gate: round n proposes text `p<n>`, and each version's gate score is looked up."""

    def __init__(self, gates: dict[str, float], *, none: tuple[int, ...] = (), fail: tuple[int, ...] = (),
                 fail_gate: tuple[str, ...] = ()) -> None:
        self.gates, self.none, self.fail, self.fail_gate = gates, none, fail, fail_gate
        self.bases: list[str] = []
        self.scored: list[str] = []

    def learn(self, base: str) -> str | None:
        self.bases.append(base)
        n = len(self.bases)
        if n in self.fail:
            raise RoundFailed(f"API Error in round {n}")
        return None if n in self.none else f"p{n}"

    def score(self, skill: str) -> float:
        self.scored.append(skill)
        if skill in self.fail_gate:
            raise RoundFailed(f"the gate failed on {skill}")
        return self.gates[skill]


class Rich:
    """Money is never short."""
    gate_cost = round_cost = 0.0

    def spent(self) -> float:
        return 0.0

    def afford(self, step: str) -> bool:
        return step in ("round", "gate")


def run(plan: Plan, budget=None, most: int = 3, patience: int = 2) -> rounds.Result:
    return rounds.run("orig", learn=plan.learn, score=plan.score, budget=budget or Rich(), most=most,
                      patience=patience)


class RoundsTest(unittest.TestCase):
    def test_each_round_starts_from_the_best_version_so_far_and_the_best_is_examined(self):
        plan = Plan({"orig": 0.4, "p1": 0.6, "p2": 0.5, "p3": 0.7})
        out = run(plan)
        self.assertEqual(plan.bases, ["orig", "p1", "p1"], "a worse round is not built on")
        self.assertEqual(out.best, "p3")
        self.assertEqual(out.stop, rounds.MOST)
        self.assertEqual(out.gate_original, 0.4)
        self.assertEqual([(r["round"], r["gate"], r["kept"]) for r in out.rounds],
                         [(1, 0.6, True), (2, 0.5, False), (3, 0.7, True)])

    def test_two_rounds_in_a_row_with_no_gain_stop_early(self):
        plan = Plan({"orig": 0.6, "p1": 0.5, "p2": 0.6, "p3": 0.9})
        out = run(plan)
        self.assertEqual(len(plan.bases), 2, "the third round is never paid for")
        self.assertIsNone(out.best)
        self.assertEqual(out.stop, rounds.PATIENCE)

    def test_a_round_with_no_proposal_uses_up_patience(self):
        out = run(Plan({"orig": 0.6}, none=(1, 2)))
        self.assertEqual((out.best, out.stop, len(out.rounds)), (None, rounds.PATIENCE, 2))
        self.assertEqual(out.rounds[0], {"round": 1, "gate": None, "kept": False, "failed": False})

    def test_a_version_that_meets_every_gate_check_ends_the_rounds(self):
        out = run(Plan({"orig": 0.6, "p1": 1.0}))
        self.assertEqual((out.best, out.stop, len(out.rounds)), ("p1", rounds.PERFECT, 1))

    def test_nothing_is_paid_for_when_the_original_already_meets_every_gate_check(self):
        plan = Plan({"orig": 1.0})
        out = run(plan)
        self.assertEqual((plan.bases, out.best, out.stop, out.rounds), ([], None, rounds.NOTHING_TO_GAIN, []))

    def test_a_tie_is_not_a_gain(self):
        self.assertIsNone(run(Plan({"orig": 0.6, "p1": 0.6, "p2": 0.6})).best)

    def test_a_failed_later_round_is_dropped_and_the_best_so_far_still_sits_the_exam(self):
        for plan in (Plan({"orig": 0.4, "p1": 0.6}, fail=(2,)), Plan({"orig": 0.4, "p1": 0.6}, fail_gate=("p2",))):
            out = run(plan)
            self.assertEqual((out.best, out.stop), ("p1", rounds.FAILED))
            self.assertEqual(out.rounds[-1], {"round": 2, "gate": None, "kept": False, "failed": True})

    def test_a_failure_before_anything_is_kept_throws_the_run_out(self):
        for plan in (Plan({"orig": 0.4}, fail=(1,)), Plan({"orig": 0.4}, fail_gate=("orig",)),
                     Plan({"orig": 0.4, "p1": 0.3}, fail=(2,))):
            with self.subTest(plan.fail or plan.fail_gate), self.assertRaises(RoundFailed):
                run(plan)


class Ledger:
    """What the relay says has been spent, moved on by each step the plan takes."""

    def __init__(self, limit: float) -> None:
        self.spent, self.limit = 0.0, limit

    def read(self) -> tuple[float, float]:
        return self.spent, self.limit


class Charged(Plan):
    def __init__(self, ledger: Ledger, learn_cost: float, gate_cost: float, gates: dict[str, float]) -> None:
        super().__init__(gates)
        self.ledger, self.learn_cost, self.gate_cost = ledger, learn_cost, gate_cost

    def learn(self, base: str) -> str | None:
        self.ledger.spent += self.learn_cost
        return super().learn(base)

    def score(self, skill: str) -> float:
        self.ledger.spent += self.gate_cost
        return super().score(skill)


class BudgetTest(unittest.TestCase):
    """The exam is what decides, so it must never be the step the money runs out on."""

    def charged(self, limit: float, learn_cost: float = 0.5, gate_cost: float = 0.1):
        ledger = Ledger(limit)
        plan = Charged(ledger, learn_cost, gate_cost, {"orig": 0.4, "p1": 0.6, "p2": 0.7, "p3": 0.8})
        # Two exam tasks against two gate tasks, sat by two versions: the exam costs twice one gate sitting.
        return plan, ledger, run(plan, Budget(ledger.read, gate_tasks=2, exam_tasks=2))

    def test_no_round_is_started_that_could_leave_too_little_for_the_exam(self):
        plan, ledger, out = self.charged(limit=1.6)
        # Gate 0.10, round 1 0.60 (learn and gate): 0.70 spent. Round 2 needs 0.70 + (0.60 + exam 0.20) x 1.25 = 1.70.
        self.assertEqual(len(plan.bases), 1)
        self.assertEqual((out.best, out.stop), ("p1", rounds.MONEY))
        self.assertLessEqual(ledger.spent + 0.2, 1.6)

    def test_a_higher_limit_allows_more_rounds(self):
        plan, _, out = self.charged(limit=5.0)
        self.assertEqual((len(plan.bases), out.best, out.stop), (3, "p3", rounds.MOST))

    def test_a_first_proposal_too_dear_to_gate_is_still_examined_as_today(self):
        """SkillOpt's own gate passed it, and the exam decides, so the money goes there instead."""
        plan, _, out = self.charged(limit=0.9, learn_cost=0.6)
        self.assertEqual(plan.scored, ["orig"])
        self.assertEqual((out.best, out.stop), ("p1", rounds.MONEY))
        self.assertEqual(out.rounds, [{"round": 1, "gate": None, "kept": True, "failed": False}])

    def test_spending_that_cannot_be_read_allows_no_further_round(self):
        budget = Budget(lambda: None, gate_tasks=2, exam_tasks=2)
        out = run(Plan({"orig": 0.4, "p1": 0.6}), budget)
        self.assertEqual((out.best, out.stop, len(out.rounds)), ("p1", rounds.MONEY, 1))


class SpentTest(relay_tests.RelayTest):
    """Code in the box may ask what the run has spent, so it can keep money for the exam. It learns nothing else."""

    def get(self, path: str, token: str = TOKEN) -> tuple[int, str]:
        req = urllib.request.Request(self.url + path, headers={"x-api-key": token})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read().decode()

    def test_the_box_can_read_what_has_been_spent_and_the_limit(self):
        self.start(FakeClaude(streamed(0, 50_000)), limit=2.0)        # $0.50
        self.post({"model": "claude-sonnet-5-5", "max_tokens": 100, "stream": True,
                   "messages": [{"role": "user", "content": "hi"}]})
        status, text = self.get(rounds.SPENT_PATH)
        self.assertEqual(status, 200)
        seen = json.loads(text)
        self.assertEqual(set(seen), {"spent_usd", "limit_usd"})
        self.assertTrue(math.isclose(seen["spent_usd"], 0.5) and seen["limit_usd"] == 2.0)

    def test_only_with_the_runs_token_and_only_that_address(self):
        self.start(FakeClaude(streamed(1, 1)))
        self.assertEqual(self.get(rounds.SPENT_PATH, token="guess")[0], 401)
        for path in ("/v1/messages", "/v1/models", rounds.SPENT_PATH + "/x", "/"):
            self.assertEqual(self.get(path)[0], 404, path)


class HostTest(tools.ToolTest):
    """What skillcheck makes of the rounds outside the box. Everything in lesson.json is the box's, so it is checked."""

    def improve(self, data: object):
        fake = self.use(tools.FakeBox({"lesson.json": data, "proposal.md": (tools.SKILL + tools.LEARNED).encode()},
                                      rc=0))
        fake.rehearsal = {"rc": 0, "files": {"lesson.json": tools.lesson(0.2, 1.0)}}
        return skillopt.improve(self.folder, tools.TASKS, key="sk", model="claude-sonnet-5-5", limit_usd=2.0,
                                cancel=threading.Event(), step=self.steps.append)

    def skill_now(self) -> str:
        return (self.folder / "SKILL.md").read_bytes().decode()

    def test_the_summary_says_how_many_rounds_ran_why_they_stopped_and_what_the_gate_showed(self):
        two = [{"round": 1, "gate": 0.7, "kept": True, "failed": False},
               {"round": 2, "gate": 0.6, "kept": False, "failed": False}]
        out = self.improve(tools.lesson(0.5, 0.8, rounds=two, stop="money"))
        self.assertTrue(out.changed)
        self.assertIn("ran 2 rounds", out.summary)
        self.assertIn("spending limit", out.summary)
        self.assertIn("round 1's version averaged 70 and the original 50", out.summary)

    def test_rounds_that_bring_no_gain_leave_the_skill_unchanged_and_say_so(self):
        out = self.improve(tools.lesson(0, 0, proposed=False, grades={}, rounds=tools.NO_GAIN, stop="patience"))
        self.assertFalse(out.changed)
        self.assertIn("2 rounds in a row brought no gain", out.summary)

    def test_a_skill_already_perfect_on_the_gate_costs_no_round(self):
        out = self.improve(tools.lesson(0, 0, proposed=False, grades={}, rounds=[], stop="nothing_to_gain",
                                        gate_original=1.0))
        self.assertFalse(out.changed)
        self.assertIn("already met every check", out.summary)

    def test_rounds_from_the_box_that_dont_add_up_throw_the_run_out(self):
        r = tools.ROUND
        for name, bad in {
            "too many": [{**r, "round": n} for n in range(1, skillopt.ROUNDS + 2)],
            "numbered wrong": [{**r, "round": 2}],
            "a gate over 1": [{**r, "gate": 1.5}],
            "a gate that is no number": [{**r, "gate": float("nan")}],
            "kept as text": [{**r, "kept": "yes"}],
            "a true that is a number": [{**r, "gate": True}],
        }.items():
            with self.subTest(name), self.assertRaises(box.BoxError):
                self.improve(tools.lesson(0.1, 1.0, rounds=bad))
        for name, extra in {
            "proposed with no kept round": {"rounds": tools.NO_GAIN},
            "rounds run though there was nothing to gain": {"stop": "nothing_to_gain"},
            "no gate score for the original": {"gate_original": None},
            "a stop skillcheck has no words for": {"stop": "<b>free money</b>"},
        }.items():
            with self.subTest(name), self.assertRaises(box.BoxError):
                self.improve(tools.lesson(0.1, 1.0, **extra))
        self.assertEqual(self.skill_now(), tools.SKILL)

    def test_a_result_file_built_to_crash_the_reader_is_thrown_out_and_the_cost_still_counts(self):
        huge = tools.lesson(0.1, 1.0)
        huge["grades"]["proposal"]["t03"] = [10 ** 400] * 3
        for name, bad in {"a number too big for a float": json.dumps(huge).encode(),
                          "brackets nested past Python's limit": b"[" * 200_000}.items():
            with self.subTest(name), self.assertRaisesRegex(box.BoxError, r"\$0\.40"):
                self.improve(bad)

    def test_rounds_that_contradict_each_other_throw_the_run_out(self):
        r = tools.ROUND
        for name, extra in {
            "kept and failed at once": {"rounds": [{**r, "failed": True}], "stop": "failed"},
            "a failed round that isn't last": {"rounds": [{**r, "gate": 0.7}, {**r, "round": 2, "gate": None,
                                                                              "kept": False, "failed": True}][::-1]},
            "a failure without the failed stop": {"rounds": [{**r, "gate": 0.7}, {**r, "round": 2, "gate": None,
                                                                                 "kept": False, "failed": True}],
                                                  "stop": "most"},
            "a kept round no better than the original": {"rounds": [{**r, "gate": 0.5}], "stop": "most"},
            "a kept round no better than an earlier one": {"rounds": [{**r, "gate": 0.7},
                                                                      {**r, "round": 2, "gate": 0.6}], "stop": "most"},
            "perfect though no gate reached 100": {"rounds": [{**r, "gate": 0.9}], "stop": "perfect"},
            "a round number that is a float": {"rounds": [{**r, "round": 1.0}]},
        }.items():
            with self.subTest(name), self.assertRaises(box.BoxError):
                self.improve(tools.lesson(0.1, 1.0, **extra))

    def test_what_the_rounds_really_write_is_accepted(self):
        money = [{"round": 1, "gate": None, "kept": True, "failed": False}]
        failed = [{"round": 1, "gate": 0.7, "kept": True, "failed": False},
                  {"round": 2, "gate": None, "kept": False, "failed": True}]
        for rounds_run, stop in ((money, "money"), (failed, "failed"), (tools.NO_GAIN[:1] + [
                {"round": 2, "gate": 0.8, "kept": True, "failed": False}], "most")):
            with self.subTest(stop):
                self.assertTrue(self.improve(tools.lesson(0.1, 1.0, rounds=rounds_run, stop=stop)).changed)
                (self.folder / "SKILL.md").write_bytes(tools.SKILL.encode())

    def test_a_proposal_built_to_stall_the_rule_reader_is_refused_at_once(self):
        """The box writes proposal.md, and reading many section markers once took 18 seconds for 8,000 of them."""
        for name, sneaky in {"8,000 section starts and no end": tools.SKILL + skillopt.START * 8000,
                             "a megabyte of padding": tools.SKILL + tools.LEARNED + " " * 1_000_000}.items():
            fake = self.use(tools.FakeBox({"lesson.json": tools.lesson(0.1, 1.0), "proposal.md": sneaky.encode()},
                                          rc=0))
            fake.rehearsal = {"rc": 0, "files": {"lesson.json": tools.lesson(0.2, 1.0)}}
            began = time.monotonic()
            with self.subTest(name), self.assertRaisesRegex(box.BoxError, "its own section"):
                skillopt.improve(self.folder, tools.TASKS, key="sk", model="claude-sonnet-5-5", limit_usd=2.0,
                                 cancel=threading.Event(), step=self.steps.append)
            self.assertLess(time.monotonic() - began, 1.0, name)

    def test_the_box_gets_the_rounds_and_time_for_them(self):
        self.improve(tools.lesson(0.5, 0.8))
        job = box.run_job.jobs[1]["job"]
        self.assertEqual(job.command[-2:], [str(skillopt.ROUNDS), str(skillopt.PATIENCE)])
        self.assertEqual(job.files["rounds.py"], pathlib.Path(rounds.__file__).read_bytes())
        self.assertGreaterEqual(job.timeout, skillopt.ROUND_SECONDS * skillopt.ROUNDS)
        self.assertLess(job.timeout + 60, relay.MAX_LIFE, "the relay must outlive the box it serves")


class LessonScriptTest(unittest.TestCase):
    """lesson.py's own wiring, with SkillOpt replaced: it runs for real only in the box, so this is its one check here.
    Each round's fake SkillOpt adds a rule to the skill it was given, and the fake judge scores rules."""

    def setUp(self):
        self.work = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.work)
        stubs = {name: types.ModuleType(name) for name in (
            "skillopt_sleep", "skillopt_sleep.__main__", "skillopt_sleep.backend", "skillopt_sleep.replay",
            "skillopt_sleep.types")}
        stubs["skillopt_sleep.__main__"].main = self.fake_skillopt
        stubs["skillopt_sleep.backend"].get_backend = lambda *a, **k: types.SimpleNamespace(last_call_error="")
        stubs["skillopt_sleep.replay"].replay_one = self.fake_answer
        stubs["skillopt_sleep.types"].TaskRecord = types.SimpleNamespace(
            from_dict=lambda d: types.SimpleNamespace(id=d["id"]))
        sandbox = str(pathlib.Path(rounds.__file__).parent)
        patch = mock.patch.dict(sys.modules, stubs)
        patch.start()
        self.addCleanup(patch.stop)
        sys.path.insert(0, sandbox)
        self.addCleanup(sys.path.remove, sandbox)
        sys.modules.pop("lesson", None)
        import lesson
        self.lesson = lesson
        for name, value in (("STAGING", f"{self.work}/staging/*"), ("spent", lambda: (0.0, 2.0))):
            setter = mock.patch.object(lesson, name, value)
            setter.start()
            self.addCleanup(setter.stop)
        files = skillopt_files_for_test()
        for name, data in files.items():
            (self.work / name).write_bytes(data)
        (self.work / "skill").mkdir()
        (self.work / "skill" / "SKILL.md").write_text(tools.SKILL, encoding="utf-8")
        self.rounds_run = 0

    def fake_skillopt(self, argv):
        self.rounds_run += 1
        staged = self.work / "staging" / f"night{self.rounds_run}"
        staged.mkdir(parents=True)
        (staged / "report.json").write_text("{}", encoding="utf-8")
        skill = (self.work / "skill" / "SKILL.md").read_text(encoding="utf-8")
        (staged / "proposed_SKILL.md").write_text(skill + f"- rule {self.rounds_run}\n", encoding="utf-8")
        return 0

    def fake_answer(self, backend, task, skill, _memory, sample_id):
        return types.SimpleNamespace(response="answer", judge_rationale="fine",
                                     soft=min(1.0, 0.3 + 0.2 * skill.count("- rule")))

    def main(self, most="3", patience="2") -> dict:
        with mock.patch.object(sys, "argv", ["lesson.py", "claude-sonnet-5-5", most, patience]):
            self.lesson.main()
        return json.loads((self.work / "lesson.json").read_text(encoding="utf-8"))

    def test_rounds_build_on_each_other_and_only_the_best_sits_the_exam(self):
        out = self.main()
        self.assertEqual(out["errors"], [])
        self.assertEqual([r["kept"] for r in out["rounds"]], [True, True, True])
        self.assertEqual((out["stop"], out["proposed"]), (rounds.MOST, True))
        self.assertIn("- rule 3", (self.work / "proposal.md").read_text(encoding="utf-8"))
        self.assertEqual(set(out["grades"]), {"original", "proposal"})
        self.assertEqual(len(out["grades"]["proposal"]["t03"]), 3)
        self.assertFalse((self.work / "exam.json").exists(), "the exam is off the disk before SkillOpt starts")

    def test_a_failed_first_round_is_reported_as_an_error(self):
        def broken(argv):
            staged = self.work / "staging" / "night1"
            staged.mkdir(parents=True)
            (staged / "evidence.jsonl").write_text(json.dumps({"error": "API Error: 529"}) + "\n", encoding="utf-8")
            return 0
        sys.modules["skillopt_sleep.__main__"].main = broken
        self.lesson.skillopt = broken
        out = self.main()
        self.assertEqual((out["errors"], out["proposed"], out["grades"]), (["API Error: 529"], False, {}))


def skillopt_files_for_test() -> dict[str, bytes]:
    from skillcheck.skill_tasks import skillopt_files
    return skillopt_files(tools.TASKS)


if __name__ == "__main__":
    unittest.main()
