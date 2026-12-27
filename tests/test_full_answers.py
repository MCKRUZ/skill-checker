"""Whole answers on the Test tab. A run's list keeps the first part of each answer, so the list stays small enough to
come through Avast's ~255 KB cut on local replies; the whole answer is kept apart and read one at a time."""
from __future__ import annotations

import json
import unittest

import test_trials_service as service_tests
from skillcheck import waza
from skillcheck.service import answers
from skillcheck.service.protocol import ApiError

LONG = "Paragraph of a long answer. " * 1000          # 28,000 characters: more than the list keeps


def scored(first: str, second: str = "short") -> dict:
    half = {"answer": first, "error": "", "marks": [{"met": True, "why": ""}]}
    return {**service_tests.SCORE, "per": "check", "tasks": [
        {"id": "t01", "prompt": "Do it", "should_use": True, "checks": ["The answer is done"],
         "with": half, "without": {**half, "answer": second}}]}


class SplitTest(unittest.TestCase):
    def test_a_long_answer_is_cut_in_the_list_and_kept_whole_apart(self):
        result, rows = answers.split("tr_1", scored(LONG))
        kept = result["tasks"][0]["with"]
        self.assertEqual((len(kept["answer"]), kept["cut"]), (waza.KEEP, True))
        self.assertEqual(rows, [{"id": "tr_1:t01:with", "run_id": "tr_1", "task_id": "t01", "half": "with",
                                 "text": LONG}])
        self.assertNotIn("cut", result["tasks"][0]["without"], "a short answer is already whole")

    def test_one_answer_can_never_make_a_reply_too_big_to_come_through(self):
        """JSON writes a control character as six bytes, so the cap is on the written size, not the length."""
        for name, text in {"plain": "a" * 200_000, "control characters": "\x01" * 200_000,
                           "quotes": '"' * 200_000, "wide characters": "€" * 200_000}.items():
            with self.subTest(name):
                _, rows = answers.split("tr_1", scored(text))
                written = len(json.dumps(rows[0]["text"], ensure_ascii=False).encode("utf-8"))
                self.assertLessEqual(written, answers.FULL)
                self.assertGreater(written, answers.FULL * 0.8, "and not cut much shorter than it needs")

    def test_a_run_scored_the_older_way_or_with_nothing_long_is_left_alone(self):
        self.assertEqual(answers.split("tr_1", scored("short")), (scored("short"), []))
        older = {**scored(LONG), "per": None}
        self.assertEqual(answers.split("tr_1", {"tasks": []}), ({"tasks": []}, []))
        self.assertEqual(len(answers.split("tr_1", older)[1]), 1)


class WazaKeepsTest(unittest.TestCase):
    def test_waza_hands_over_the_whole_answer_for_skillcheck_to_split(self):
        run = {"final_output": LONG, "status": "passed", "validations": {}}
        self.assertEqual(waza._answer(run, ("The answer is done",))["answer"], LONG)


class ClippedTest(unittest.TestCase):
    """An answer too long to keep even apart loses its end, and the Test tab must say so rather than call it whole."""

    def stored(self, final_output: str) -> tuple[dict, list[dict]]:
        half = waza._answer({"final_output": final_output, "status": "passed", "validations": {}}, ("Done",))
        result, rows = answers.split("tr_1", {**scored("short"), "tasks": [{**scored("short")["tasks"][0],
                                                                              "with": half}]})
        return result["tasks"][0]["with"], rows

    def test_an_answer_longer_than_what_is_kept_is_marked_clipped(self):
        for name, text in {"long": "a" * 70_000, "short but written large": '"' * 40_000}.items():
            with self.subTest(name):
                half, rows = self.stored(text)
                self.assertTrue(half.get("clipped"), "the end of this answer is gone")
                self.assertLess(len(rows[0]["text"]), len(text))

    def test_an_answer_kept_whole_is_not_marked(self):
        half, rows = self.stored(LONG)
        self.assertEqual(rows[0]["text"], LONG)
        self.assertNotIn("clipped", half)


class ServiceTest(service_tests.TrialsBase):
    def run_with(self, result: dict) -> dict:
        self.score.side_effect = lambda *_a, **_k: result
        self.ready()
        self.done(self.api["trials.score"]({"version_id": self.version()}))
        return self.look()["runs"][0]

    def test_the_whole_answer_is_read_one_at_a_time(self):
        run = self.run_with(scored(LONG))
        listed = run["result"]["tasks"][0]["with"]
        self.assertEqual((len(listed["answer"]), listed["cut"]), (waza.KEEP, True))
        whole = self.api["trials.answer"]({"run_id": run["id"], "task_id": "t01", "half": "with"})
        self.assertEqual(whole, {"text": LONG})

    def test_asking_for_an_answer_that_was_never_cut_or_does_not_exist_is_a_plain_error(self):
        run = self.run_with(scored(LONG))
        for p in ({"run_id": run["id"], "task_id": "t01", "half": "without"},
                  {"run_id": run["id"], "task_id": "t09", "half": "with"},
                  {"run_id": "tr_none", "task_id": "t01", "half": "with"},
                  {"run_id": run["id"], "task_id": "t01", "half": "both"}):
            with self.subTest(p), self.assertRaises(ApiError):
                self.api["trials.answer"](p)

    def test_removing_the_skill_removes_its_whole_answers(self):
        self.run_with(scored(LONG))
        self.api["skills.remove"]({"skill_id": self.skill})
        self.assertEqual(self.service.store.all("SELECT * FROM answers"), [])


if __name__ == "__main__":
    unittest.main()
