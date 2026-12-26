"""What skillcheck makes of `claude plugin eval`. The box is replaced: nothing runs and nothing is spent.

The results' shape is the one claude plugin eval 2.1.329 wrote through the practice relay on 2026-12-20."""
from __future__ import annotations

import json
import re
import threading

from skillcheck import plugin_eval
from skillcheck.sandbox import box
from skillcheck.skill_tasks import SkillTask, SkillTasks
from test_trials_tools import FakeBox, ToolTest

CHECKS = ("The answer does one", "The answer does two")
TASKS = SkillTasks((SkillTask("t01", "Do 1", "Done", CHECKS, True, "learn"),
                    SkillTask("t02", "Stay out", "Done", CHECKS, False, "")))


def run(marks: str, picked: bool | None = None, error: str | None = None) -> dict:
    """One run: a mark per check (1 met, 0 missed), and whether Claude picked the skill (with the skill only)."""
    graders = [{"name": f"check-{n:02d}", "passed": m == "1", "weight": 1, "withOnly": False, "scored": True,
                "explanation": "judge votes: PASS PASS PASS" if m == "1" else "judge votes: FAIL FAIL PASS",
                "judgeVotes": [m == "1"] * 3, "evidence": "the answer"} for n, m in enumerate(marks, 1)]
    if picked is not None:
        graders.append({"name": "picked-skill", "passed": picked, "weight": 1, "withOnly": True, "scored": False,
                        "explanation": "Skill called 1x"})
    return {"score": 0.5, "passed": False, "turns": 2, "costUsd": 0.01, "judgeCostUsd": 0.001, "error": error,
            "skippedPaidGraders": False, "graders": [] if error else graders}


def results(with_: tuple, without: tuple, picked: tuple = (True, False), **extra) -> dict:
    return {"schemaVersion": 1, "partial": False, "costUsd": 0.5, **extra, "cases": [
        {"name": t.id, "promptMarkdown": t.prompt,
         "arms": {"with": [run(w, p)], "without": [run(o)]}}
        for t, w, o, p in zip(TASKS.tasks, with_, without, picked, strict=True)]}


def practice() -> dict:
    return results(("11", "11"), ("11", "11"))


class PluginEvalTest(ToolTest):
    def fake(self, report: dict, **result) -> FakeBox:
        fake = FakeBox({"results.json": report}, **result)
        fake.rehearsal = {"files": {"results.json": practice()}}
        return fake

    def score(self, fake: FakeBox) -> dict:
        self.use(fake)
        return plugin_eval.score(self.folder, "my-skill", TASKS, key="sk", model="claude-sonnet-5-5", limit_usd=2.0, cancel=threading.Event(),
                                 step=self.steps.append)

    def test_the_skill_is_wrapped_as_a_plugin_with_one_case_per_task(self):
        fake = self.fake(results(("11", "10"), ("10", "10")))
        self.score(fake)
        files = fake.jobs[0]["job"].files
        self.assertEqual("skillcheck-my-skill", json.loads(files["plugin/.claude-plugin/plugin.json"])["name"])
        self.assertIn("plugin/skills/my-skill/SKILL.md", files)
        prompt = files["plugin/evals/t01/prompt.md"].decode()
        self.assertIn('allowed_tools: ["Read", "Glob", "Grep", "Skill"]', prompt)
        self.assertTrue(prompt.endswith("---\nDo 1\n"))
        check = files["plugin/evals/t01/graders/check-02.md"].decode()
        self.assertTrue(check.startswith("---\ntype: llm\nweight: 1\n---\n"))
        self.assertIn("The answer does two", check)
        picked = files["plugin/evals/t01/graders/picked-skill.md"].decode()
        self.assertIn("min: 1", picked)
        # Claude Code offers its own skills too, so only a call to this one counts.
        pattern = re.search(r"^input_match: '(.+)'$", picked, re.M).group(1)
        self.assertNotIn('\\"', pattern, "a quote needs no backslash, and JavaScript may refuse one")
        for name, counts in (("skillcheck-my-skill:my-skill", True), ("my-skill", True), ("claude-api", False),
                             ("my-skill-two", False)):
            self.assertEqual(counts, bool(re.search(pattern, json.dumps({"skill": name}))), name)
        self.assertIn("max: 0", files["plugin/evals/t02/graders/picked-skill.md"].decode())

    def test_it_runs_both_halves_with_a_ceiling_under_the_relays_limit_and_publishes_nothing(self):
        fake = self.fake(results(("11", "10"), ("10", "10")))
        self.score(fake)
        paid = fake.jobs[1]
        cmd = paid["job"].command
        self.assertEqual(["python", "-I", "eval_answers.py", "claude", "plugin", "eval", "plugin"], cmd[:7])
        for flag in (["--ablation", "with-without"], ["--no-publish"], ["--trust-plugin"], ["-j", "1"],
                     ["--runs", "1"], ["--judge-model", plugin_eval.JUDGE], ["--threshold", "0"],
                     ["--disallow-tools", "Agent"], ["--max-cost-usd", "1.80"]):
            self.assertIn(" ".join(flag), " ".join(cmd))
        self.assertEqual((paid["watch"], paid["prompts"]), ("skillcheck-my-skill:my-skill", ["Do 1", "Stay out"]))
        self.assertEqual(plugin_eval.JUDGE, paid["judge_model"])
        self.assertTrue(fake.jobs[0]["practice"])

    def test_the_score_counts_checks_and_says_whether_claude_picked_the_skill(self):
        out = self.score(self.fake(results(("11", "10"), ("10", "10"), picked=(True, True))))
        self.assertEqual((out["with"], out["without"], out["of"], out["per"], out["tool"]),
                         (3, 2, 4, "check", "claude"))
        first = out["tasks"][0]
        self.assertEqual([m["met"] for m in first["without"]["marks"]], [True, False])
        self.assertEqual(first["without"]["marks"][1]["why"], "judge votes: FAIL FAIL PASS")
        self.assertEqual("the answer", first["with"]["answer"])
        # The second task's grader passed because Claude stayed out of it, as it should.
        self.assertEqual([True, False], [t["used_skill"] for t in out["tasks"]])

    def test_a_run_that_broke_is_unmarked_and_keeps_its_error(self):
        answer = plugin_eval._answer(run("", error="timed out after 600s"), TASKS.tasks[0])
        self.assertEqual(([None, None], "timed out after 600s"), ([m["met"] for m in answer["marks"]], answer["error"]))

    def test_too_few_graded_checks_is_an_error_like_waza(self):
        # One broken run of four leaves half the checks unmarked in both halves: under waza's 85%, so no score.
        report = results(("11", "11"), ("11", "11"))
        report["cases"][1]["arms"]["without"] = [run("", error="timed out after 600s")]
        with self.assertRaises(box.BoxError):
            self.score(self.fake(report))

    def test_a_partial_run_or_a_missing_half_is_an_error_never_a_score(self):
        missing = results(("11", "11"), ("11", "11"))
        missing["cases"][0]["arms"]["without"] = []
        for name, report in (("partial", results(("11", "11"), ("11", "11"), partial=True,
                                                 partialReason="cost_ceiling")),
                             ("missing half", missing)):
            with self.subTest(name), self.assertRaises(box.BoxError):
                self.score(self.fake(report))

    def test_a_rehearsal_whose_judge_marks_do_not_come_through_stops_before_any_money_is_spent(self):
        fake = self.fake(results(("11", "10"), ("10", "10")))
        fake.rehearsal = {"files": {"results.json": results(("10", "11"), ("11", "11"))}}
        with self.assertRaises(box.BoxError):
            self.score(fake)
        self.assertEqual(1, len(fake.jobs))

    def test_each_half_says_what_it_cost_and_whether_it_was_worth_it(self):
        fake = self.fake(results(("11", "11"), ("10", "10")), spent_with_usd=0.3, spent_without_usd=0.2)
        out = self.score(fake)
        self.assertEqual((out["cost_with_usd"], out["cost_without_usd"]), (0.3, 0.2))
        # Two tasks can't rule out chance, so the gain counts as none, and the skill costs half as much again.
        self.assertEqual("worse_on_both", out["worth"]["label"])



def alone(marks: str, **extra) -> dict:
    """Claude Code with no skill: the eval's one arm, on the practice task only."""
    return {"schemaVersion": 1, "partial": False, "costUsd": 0.2, **extra,
            "cases": [{"name": "t01", "promptMarkdown": "Do 1", "arms": {"with": [run(marks)]}}]}


class BaselineTest(ToolTest):
    """Where Claude Code falls short with no skill, so a skill can be written to fix it."""

    def baseline(self, report: dict | bytes, **result) -> tuple[dict, FakeBox]:
        fake = self.use(FakeBox({"results.json": report}, **result))
        fake.rehearsal = {"files": {"results.json": alone("11")}}
        out = plugin_eval.baseline(TASKS, key="sk", model="claude-sonnet-5-5", limit_usd=2.0,
                                   cancel=threading.Event(), step=self.steps.append)
        return out, fake

    def test_only_the_practice_tasks_go_in_with_no_skill_and_no_skill_grader(self):
        _, fake = self.baseline(alone("10"))
        self.assertTrue(fake.jobs[0]["practice"])
        files, cmd = fake.jobs[1]["job"].files, " ".join(fake.jobs[1]["job"].command)
        self.assertFalse([f for f in files if f.startswith("plugin/skills/")])
        self.assertFalse([f for f in files if "picked-skill" in f])
        self.assertIn("plugin/evals/t01/prompt.md", files)
        self.assertNotIn("plugin/evals/t02/prompt.md", files, "only practice tasks: gate and exam stay unseen")
        for flag in ("--ablation none", "--no-publish", "--max-cost-usd 1.80", "--disallow-tools Agent"):
            self.assertIn(flag, cmd)
        self.assertEqual((fake.jobs[1]["watch"], fake.jobs[1]["prompts"]), ("", ["Do 1"]))

    def test_each_check_missed_without_a_skill_comes_back_with_the_answer(self):
        out, _ = self.baseline(alone("10"))
        self.assertEqual(out["cost_usd"], 0.4)
        (task,) = out["tasks"]
        self.assertEqual((task["id"], task["prompt"], task["checks"]), ("t01", "Do 1", list(CHECKS)))
        self.assertEqual([m["met"] for m in task["without"]["marks"]], [True, False])
        self.assertEqual(task["without"]["answer"], "the answer")

    def test_results_that_are_not_one_no_skill_run_of_every_practice_task_are_refused(self):
        two_arms = alone("10")
        two_arms["cases"][0]["arms"]["without"] = [run("10")]
        for name, report, extra in (("two arms", two_arms, {}), ("ended early", alone("10", partial=True), {}),
                                    ("a task never given", alone("10"), {"seen_without": frozenset()}),
                                    ("stopped", alone("10"), {"stopped": "the $2.00 spending limit was reached"})):
            with self.subTest(name), self.assertRaises(box.BoxError):
                self.baseline(report, **extra)

    def test_a_run_whose_checks_went_unmarked_is_an_error_never_a_clean_sheet(self):
        # A broken run leaves every mark empty; read as "missed nothing", the draft would ignore the money spent.
        with self.assertRaises(box.BoxError) as caught:
            self.baseline({**alone(""), "cases": [{"name": "t01", "promptMarkdown": "Do 1",
                                                   "arms": {"with": [run("", error="rate limited")]}}]})
        self.assertIn("Only 0 of 2 checks could be graded", str(caught.exception))

    def test_results_built_to_break_the_reader_are_refused_with_what_was_spent(self):
        nested = b"[" * 5000 + b"]" * 5000
        long_reason = alone("10", partial=True, partialReason="x" * 100_000)
        for name, report in (("nested", nested), ("long reason", long_reason)):
            with self.subTest(name), self.assertRaises(box.BoxError) as caught:
                self.baseline(report)
            self.assertLess(len(str(caught.exception)), 10_000)


if __name__ == "__main__":
    import unittest
    unittest.main()
