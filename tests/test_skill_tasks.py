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


def task(n: int) -> dict:
    return {"prompt": f"Do thing {n}", "expected_output": f"Thing {n} done", "assertions": [f"The answer does {n}"]}


def answer(use: int = 9, not_use: int = 1, stop: str = "end_turn", unfair: str = "") -> dict:
    tests = {"should_use": [task(i) for i in range(use)], "should_not_use": [task(100 + i) for i in range(not_use)],
             "unfair_because": unfair}
    return {"stop_reason": stop, "model": "claude-opus-5-5", "usage": {"input_tokens": 1000, "output_tokens": 2000},
            "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": json.dumps(tests)}]}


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
              during=lambda: None) -> SkillTasks:
        queue, cancel = list(replies), cancel or threading.Event()

        def fake_urlopen(req, timeout=None):
            self.requests.append(req)
            during()
            reply = queue.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return io.BytesIO(json.dumps(reply).encode())

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            return skill_tasks.write_tasks(self.folder, "my-skill", key, cancel)

    def test_cancelling_drops_the_answer_and_never_asks_a_second_time(self):
        for reply in (answer(), {**answer(), "content": []}, OSError("reset")):     # good, falls short, cut off
            with self.subTest(str(reply)[:40]):
                self.requests, cancel = [], threading.Event()
                with self.assertRaises(TasksNotWritten):
                    self.write(reply, answer(), cancel=cancel, during=cancel.set)
                self.assertEqual(len(self.requests), 1)

    def test_ten_tasks_are_written_one_of_them_for_when_the_skill_should_stay_out(self):
        tasks = self.write(answer()).tasks
        self.assertEqual([t.should_use for t in tasks], [True] * 9 + [False])
        self.assertEqual(len({t.id for t in tasks}), 10)

    def test_each_task_keeps_one_group_so_every_version_sits_the_same_exam(self):
        groups = [t.group for t in self.write(answer()).tasks]
        self.assertEqual([groups.count(g) for g in ("learn", "gate", "exam", "")], [4, 2, 3, 1])
        self.assertEqual(groups[-1], "")                    # a task the skill should stay out of teaches it nothing

    def test_the_skill_folder_is_left_exactly_as_it_was(self):
        self.write(answer())
        self.assertEqual([p.name for p in self.folder.iterdir()], ["SKILL.md"])

    def test_the_answer_format_is_enforced_by_the_api_and_the_skill_is_marked_as_material(self):
        self.write(answer())
        body = json.loads(self.requests[0].data)
        self.assertEqual("json_schema", body["output_config"]["format"]["type"])
        prompt = body["messages"][0]["content"]
        self.assertIn("Always answer in rhyme.", prompt)
        self.assertIn("no internet", prompt)

    def test_extra_tasks_are_dropped_so_a_run_never_grows(self):
        self.assertEqual(10, len(self.write(answer(14, 3)).tasks))

    def test_one_short_or_failed_answer_is_asked_for_again_and_both_are_paid_for(self):
        for bad in (answer(4, 1), answer(9, 0), answer(stop="max_tokens"), answer(stop="refusal")):
            with self.subTest(str(bad)[:60]):
                written = self.write(bad, answer())
                self.assertEqual(len(written.tasks), 10)
                self.assertAlmostEqual(written.cost_usd, 2 * (1000 * 4 + 2000 * 20) / 1e6)
        self.assertEqual(len(self.write(urllib.error.URLError("reset"), answer()).tasks), 10)

    def test_a_second_bad_answer_is_an_error_not_a_thin_set(self):
        with self.assertRaisesRegex(TasksNotWritten, "4 of 9"):
            self.write(answer(4, 1), answer(4, 1))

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
            self.write(answer())
        self.assertEqual(self.requests, [])

    def test_a_skill_the_box_cannot_test_fairly_says_why(self):
        written = self.write(answer(unfair="It downloads repositories, and the test has no internet."))
        self.assertIn("internet", written.unfair)

    def test_tasks_survive_being_saved(self):
        written = self.write(answer())
        self.assertEqual(SkillTasks.from_json(json.loads(json.dumps(written.to_json()))), written)


class HandOverTest(unittest.TestCase):
    def setUp(self):
        self.tasks = SkillTasks.from_json({"unfair": "", "cost_usd": 0.0, "tasks": [
            {"id": f"t{i:02d}", "prompt": f'Say "{i}": {{x}}\n\x07- é 😀', "expected": f"done {i}",
             "checks": [f"check {i}a", f"check {i}b"], "should_use": i < 4, "group": g}
            for i, g in enumerate(["learn", "gate", "exam", "learn", ""])]})

    def test_waza_gets_every_task_with_the_same_checks_for_both_halves(self):
        files = skill_tasks.waza_files(self.tasks, "my-skill")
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
        text = skill_tasks.waza_files(self.tasks, "my-skill")["tasks/t00.yaml"].decode()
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
