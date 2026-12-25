"""The test tasks Claude writes for a skill, and how waza and SkillOpt each get them."""
from __future__ import annotations

import io
import json
import os
import tempfile
import threading
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from skillcheck import skill_tasks
from skillcheck.skill_tasks import SkillTasks, TasksNotWritten


CALL = (1000 * 4 + 2000 * 20) / 1e6           # what each made-up reply costs


def reply_with(data: dict, stop: str = "end_turn") -> dict:
    return {"stop_reason": stop, "model": "claude-opus-5-5", "usage": {"input_tokens": 1000, "output_tokens": 2000},
            "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": json.dumps(data)}]}


def answer(part: int = 0, use: int = 3, not_use: int | None = None, stop: str = "end_turn", unfair: str = "") -> dict:
    """A few of the requests, from one of the three calls that read the skill. The last adds one to stay out of."""
    not_use = int(part == 2) if not_use is None else not_use
    return reply_with({"should_use": [f"Do thing {part * 3 + i}." for i in range(use)],
                       "should_not_use": [f"Do thing {100 + i}." for i in range(not_use)],
                       "unfair_because": unfair}, stop)


def answers(**first) -> list[dict]:
    return [answer(**first), answer(1), answer(2)]


def checks(ids=range(1, 11), stop: str = "end_turn") -> dict:
    """How to grade them, from the call that doesn't."""
    return reply_with({"grading": [{"id": f"t{i:02d}", "expected_output": f"Thing t{i:02d} done",
                                    "assertions": [f"The answer does t{i:02d}"]} for i in ids]}, stop)


def sent(request) -> str:
    return json.loads(request.data)["messages"][0]["content"]


def http_error(code: int) -> urllib.error.HTTPError:
    body = io.BytesIO(json.dumps({"error": {"message": "no credit"}}).encode())
    return urllib.error.HTTPError("https://x", code, "bad", {}, body)  # type: ignore[arg-type]


class WriterTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp()) / "my-skill"
        self.folder.mkdir()
        (self.folder / "SKILL.md").write_text("---\nname: my-skill\n---\nAlways answer in rhyme.\n", encoding="utf-8")
        self.requests: list = []

    def write(self, *replies, key: str = "sk-test", cancel: threading.Event | None = None,
              during=lambda: None, matched: bool = False, idea: str = "") -> SkillTasks:
        queue, cancel = list(replies), cancel or threading.Event()

        def fake_urlopen(req, timeout=None):
            self.requests.append(req)
            during()
            reply = queue.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return io.BytesIO(json.dumps(reply).encode())

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            if idea:
                return skill_tasks.write_tasks_from_idea("my-skill", idea, key, cancel, "claude-opus-5-5",
                                                         matched=matched)
            return skill_tasks.write_tasks(self.folder, "my-skill", key, cancel, "claude-opus-5-5", matched=matched)

    def test_cancelling_drops_the_answer_and_never_asks_a_second_time(self):
        for reply in (answer(), {**answer(), "content": []}, OSError("reset")):     # good, falls short, cut off
            with self.subTest(str(reply)[:40]):
                self.requests, cancel = [], threading.Event()
                with self.assertRaises(TasksNotWritten):
                    self.write(reply, answer(), cancel=cancel, during=cancel.set)
                self.assertEqual(len(self.requests), 1)

    def test_cancelling_part_way_asks_nothing_more_and_says_what_every_call_so_far_cost(self):
        for call in (2, 4):                                 # among the requests, and while the checks are written
            with self.subTest(call):
                self.requests, cancel = [], threading.Event()
                with self.assertRaisesRegex(TasksNotWritten, rf"Cancelled.*\${call * CALL:.2f}"):
                    self.write(*answers(), checks(), cancel=cancel,
                               during=lambda: len(self.requests) == call and cancel.set())
                self.assertEqual(len(self.requests), call)

    def test_whoever_writes_the_checks_never_sees_the_skill(self):
        """Checks written by someone who read the skill reward its habits: a good answer without it lost on trifles."""
        self.write(*answers(unfair="It needs rhyme."), checks())
        *writers, grader = (sent(r) for r in self.requests)
        for writer in writers:
            self.assertIn("Always answer in rhyme.", writer)
        for leak in ("rhyme", "my-skill", "should_not_use", "stay out"):
            self.assertNotIn(leak, grader)
        for i in (*range(9), 100):
            self.assertIn(f"Do thing {i}.", grader)
        for request in self.requests[:-1]:
            self.assertNotIn("assertions", request.data.decode())          # nor may the one who read it write any

    def test_long_requests_are_written_a_few_at_a_time_and_each_call_knows_the_earlier_ones(self):
        """Ten long ones in one reply could hit the length or time limit, and it would still have to be paid for."""
        self.write(*answers(), checks())
        first, second, third = (sent(r) for r in self.requests[:3])
        self.assertNotIn("Do thing", first)
        self.assertIn("Do thing 2.", second)
        for i in range(6):
            self.assertIn(f"Do thing {i}.", third)

    def test_requests_are_asked_to_be_hard_and_checks_to_look_for_what_is_easy_to_miss(self):
        """Both halves met nearly every check of short, easy tasks, which says nothing about a skill."""
        self.write(*answers(), checks())
        writer, grader = sent(self.requests[0]), sent(self.requests[-1])
        for words in ("800 to 1,300 words", "disagree", "never hint"):
            self.assertIn(words, writer)
        self.assertIn("easy to miss", grader)

    def test_each_request_gets_its_own_checks_whatever_order_they_come_in(self):
        tasks = self.write(*answers(), checks(reversed(range(1, 11)))).tasks
        for t in tasks:
            self.assertEqual((t.expected, t.checks), (f"Thing {t.id} done", (f"The answer does {t.id}",)))
        self.assertEqual([t.prompt for t in tasks][-2:], ["Do thing 8.", "Do thing 100."])

    def test_checks_that_miss_a_request_are_asked_for_again_without_new_requests(self):
        for bad in (checks(range(1, 10)), checks([*range(1, 10), 9]), checks([*range(1, 11), 11]),
                    checks(stop="max_tokens"), urllib.error.URLError("reset")):
            with self.subTest(str(bad)[:60]):
                self.requests = []
                written = self.write(*answers(), bad, checks())
                self.assertEqual(["rhyme" in sent(r) for r in self.requests], [True] * 3 + [False] * 2)
                self.assertAlmostEqual(written.cost_usd, (4 if isinstance(bad, Exception) else 5) * CALL)
        with self.assertRaisesRegex(TasksNotWritten, r"9 of 10.*\$0\.22"):
            self.write(*answers(), checks(range(1, 10)), checks(range(1, 10)))

    def test_ten_tasks_are_written_one_of_them_for_when_the_skill_should_stay_out(self):
        tasks = self.write(*answers(), checks()).tasks
        self.assertEqual([t.should_use for t in tasks], [True] * 9 + [False])
        self.assertEqual(len({t.id for t in tasks}), 10)

    def test_each_task_keeps_one_group_so_every_version_sits_the_same_exam(self):
        groups = [t.group for t in self.write(*answers(), checks()).tasks]
        self.assertEqual([groups.count(g) for g in ("learn", "gate", "exam", "")], [4, 2, 3, 1])
        self.assertEqual(groups[-1], "")                    # a task the skill should stay out of teaches it nothing

    def test_matched_variants_test_one_part_of_the_skill_per_call_across_learn_gate_and_exam(self):
        """So a rule SkillOpt learns from one variant is examined on another of the same part, not on a part it never
        practised. Off by default: it changes every new task set."""
        tasks = self.write(*answers(), checks(), matched=True)
        self.assertTrue(tasks.matched)
        self.assertEqual([t.group for t in tasks.tasks], ["learn", "gate", "exam"] * 3 + [""])
        first, second, third = (sent(r) for r in self.requests[:3])
        for writer in (first, second, third):
            self.assertIn("same part of the skill", writer)
        for later in (second, third):
            self.assertIn("a different part of the skill", later)
        self.requests = []
        plain = self.write(*answers(), checks())
        self.assertFalse(plain.matched)
        self.assertNotIn("same part of the skill", sent(self.requests[0]))

    def test_tasks_can_be_written_from_a_description_before_any_skill_exists(self):
        """So Claude can try them with no skill, and the misses can shape the skill that gets written."""
        idea = "Turn a meeting transcript into a one-page decision memo for an executive."
        tasks = self.write(*answers(), checks(), idea=idea)
        *writers, grader = (sent(r) for r in self.requests)
        for writer in writers:
            self.assertIn(idea, writer)
            self.assertIn("planned", writer)
            self.assertNotIn("Always answer in rhyme.", writer)
        self.assertNotIn(idea, grader, "whoever writes the checks never sees what the skill is for")
        self.assertEqual([t.group for t in tasks.tasks], [*skill_tasks.GROUPS, ""])

    def test_the_skill_folder_is_left_exactly_as_it_was(self):
        self.write(*answers(), checks())
        self.assertEqual([p.name for p in self.folder.iterdir()], ["SKILL.md"])

    def test_the_answer_format_is_enforced_by_the_api_and_the_skill_is_marked_as_material(self):
        self.write(*answers(), checks())
        body = json.loads(self.requests[0].data)
        for request in self.requests:
            self.assertEqual("json_schema", json.loads(request.data)["output_config"]["format"]["type"])
        prompt = body["messages"][0]["content"]
        self.assertIn("Always answer in rhyme.", prompt)
        self.assertIn("no internet", prompt)

    def test_extra_tasks_are_dropped_so_a_run_never_grows(self):
        self.assertEqual(10, len(self.write(answer(use=5), answer(1, not_use=2), answer(2, not_use=3), checks()).tasks))

    def test_one_short_or_failed_answer_is_asked_for_again_and_both_are_paid_for(self):
        for bad in (answer(use=2), answer(stop="max_tokens"), answer(stop="refusal")):
            with self.subTest(str(bad)[:60]):
                written = self.write(bad, *answers(), checks())
                self.assertEqual(len(written.tasks), 10)
                self.assertAlmostEqual(written.cost_usd, 5 * CALL)
        self.assertEqual(len(self.write(*answers()[:2], answer(2, not_use=0), answer(2), checks()).tasks), 10)
        self.assertEqual(len(self.write(urllib.error.URLError("reset"), *answers(), checks()).tasks), 10)

    def test_a_second_bad_answer_is_an_error_not_a_thin_set(self):
        with self.assertRaisesRegex(TasksNotWritten, "2 of 3"):
            self.write(answer(use=2), answer(use=2))

    def test_an_answer_that_is_not_the_agreed_json_is_an_error_in_plain_words(self):
        broken = {**answer(), "content": [{"type": "text", "text": "Sure! Here are"}]}
        with self.assertRaisesRegex(TasksNotWritten, "couldn't be read"):
            self.write(broken, broken)

    def test_asking_again_is_pointless_when_the_key_is_refused(self):
        with self.assertRaisesRegex(TasksNotWritten, "no credit"):
            self.write(http_error(401))
        self.assertEqual(len(self.requests), 1)

    def test_no_key_means_no_call(self):
        with self.assertRaisesRegex(TasksNotWritten, "key"):
            self.write(key="")
        self.assertEqual(self.requests, [])

    def test_a_skill_file_that_links_elsewhere_is_never_sent(self):
        secret = Path(tempfile.mkdtemp()) / "private.txt"
        secret.write_text("private", encoding="utf-8")
        (self.folder / "SKILL.md").unlink()
        try:
            os.symlink(secret, self.folder / "SKILL.md")
        except OSError:
            self.skipTest("this account can't make links")
        with self.assertRaisesRegex(TasksNotWritten, "link"):
            self.write(*answers(), checks())
        self.assertEqual(self.requests, [])

    def test_a_skill_the_box_cannot_test_fairly_says_why(self):
        written = self.write(*answers(unfair="It downloads repositories, and the test has no internet."), checks())
        self.assertIn("internet", written.unfair)

    def test_tasks_survive_being_saved(self):
        written = self.write(*answers(), checks())
        self.assertEqual(SkillTasks.from_json(json.loads(json.dumps(written.to_json()))), written)
        matched = self.write(*answers(), checks(), matched=True)
        self.assertEqual(SkillTasks.from_json(json.loads(json.dumps(matched.to_json()))), matched)
        older = {k: v for k, v in written.to_json().items() if k != "matched"}
        self.assertFalse(SkillTasks.from_json(older).matched, "sets saved before the option are the usual kind")


class HandOverTest(unittest.TestCase):
    def setUp(self):
        self.tasks = SkillTasks.from_json({"unfair": "", "cost_usd": 0.0, "tasks": [
            {"id": f"t{i:02d}", "prompt": f'Say "{i}": {{x}}\n\x07- é 😀', "expected": f"done {i}",
             "checks": [f"check {i}a", f"check {i}b"], "should_use": i < 4, "group": g}
            for i, g in enumerate(["learn", "gate", "exam", "learn", ""])]})

    def test_waza_gets_every_task_with_the_same_checks_for_both_halves(self):
        files = skill_tasks.waza_files(self.tasks, "my-skill", "claude-sonnet-5-5")
        self.assertEqual(len([f for f in files if f.startswith("tasks/")]), 5)
        spec = json.loads(files["eval.yaml"])
        self.assertEqual((spec["skill"], spec["config"]["skill_directories"]), ("my-skill", ["skills"]))
        one = json.loads(files["tasks/t00.yaml"])
        self.assertEqual(one["graders"][0]["type"], "prompt")
        for check in ("check 0a", "check 0b", "set_waza_grade_pass", "set_waza_grade_fail"):
            self.assertIn(check, one["graders"][0]["config"]["prompt"])
        self.assertNotIn("my-skill", one["graders"][0]["config"]["prompt"])       # the judge isn't told which half

    def test_waza_files_are_json_that_yaml_also_reads(self):
        """JSON is YAML except for split emoji escapes and control characters."""
        text = skill_tasks.waza_files(self.tasks, "my-skill", "claude-sonnet-5-5")["tasks/t00.yaml"].decode()
        self.assertIn("😀", text)
        self.assertNotIn("\\u0007", text)
        self.assertIn("\\n", text)

    def test_skillopt_never_receives_the_exam_it_will_be_scored_on(self):
        files = skill_tasks.skillopt_files(self.tasks)
        study = json.loads(files["study.json"])
        self.assertEqual([(t["id"], t["split"]) for t in study["tasks"]], 
                         [("t00", "train"), ("t01", "val"), ("t03", "train")])
        exam = json.loads(files["exam.json"])
        self.assertEqual([t["id"] for t in exam], ["t02"])
        self.assertNotIn("check 2a", files["study.json"].decode() + files["hints.txt"].decode())

    def test_skillopt_is_told_what_the_learning_tasks_are_checked_for_but_not_the_gate(self):
        """Left alone it only hears that an answer fell short, never why, and can only guess at a rule."""
        hints = skill_tasks.skillopt_files(self.tasks)["hints.txt"].decode()
        self.assertIn("check 0a", hints)
        self.assertNotIn("check 1a", hints)

    def test_each_rubric_carries_the_goal_and_every_check(self):
        study = json.loads(skill_tasks.skillopt_files(self.tasks)["study.json"])
        self.assertEqual(study["tasks"][0]["reference_kind"], "rubric")
        for words in ("done 0", "check 0a", "check 0b"):
            self.assertIn(words, study["tasks"][0]["reference"])


if __name__ == "__main__":
    unittest.main()
