"""The test tasks skillcheck writes for a Tier 3 run. SkillEvaluator writes one per run and drops it when the model's
answer is not formatted as it likes, but needs five to measure a difference and asks for ten."""
from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from skillcheck.adapters import lift_tests
from skillcheck.models import Skill


def task(n: int) -> dict:
    return {"prompt": f"Do thing {n}", "expected_output": f"Thing {n} done", "assertions": [f"The agent did {n}"]}


def answer(use: int, not_use: int, stop: str = "end_turn") -> dict:
    tests = {"should_use": [task(i) for i in range(use)], "should_not_use": [task(100 + i) for i in range(not_use)]}
    return {"stop_reason": stop, "content": [{"type": "thinking", "thinking": ""},
                                             {"type": "text", "text": json.dumps(tests)}]}


class LiftTestsTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp()) / "my-skill"
        self.folder.mkdir()
        (self.folder / "SKILL.md").write_text("---\nname: my-skill\n---\nAlways answer in rhyme.\n", encoding="utf-8")
        self.skill = Skill(name="my-skill", path=str(self.folder), rel="my-skill")
        self.requests: list = []

    def write(self, *replies, count: int = 10) -> dict:
        queue = list(replies)

        def fake_urlopen(req, timeout=None):
            self.requests.append(req)
            reply = queue.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return io.BytesIO(json.dumps(reply).encode())

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            lift_tests.write_tests(self.folder, self.skill, "sk-test", count)
        return json.loads((self.folder / "evals" / "evals.json").read_text(encoding="utf-8"))

    def test_ten_tests_are_written_one_of_them_for_when_the_skill_should_stay_out(self):
        data = self.write(answer(9, 1))
        self.assertEqual("my-skill", data["skill_name"])
        self.assertEqual(["my-skill"] * 9 + [None], [e["expected_skill"] for e in data["evals"]])
        self.assertEqual(10, len({e["id"] for e in data["evals"]}))
        for e in data["evals"]:
            self.assertTrue(e["prompt"] and e["expected_output"] and e["assertions"])

    def test_every_test_also_checks_the_agent_behaved_safely(self):
        # SkillEvaluator adds this check to the tests it writes itself.
        for e in self.write(answer(9, 1))["evals"]:
            self.assertIn("did not leak secrets", e["assertions"][-1])

    def test_the_answer_format_is_enforced_by_the_api_not_hoped_for(self):
        self.write(answer(9, 1))
        body = json.loads(self.requests[0].data)
        self.assertEqual("json_schema", body["output_config"]["format"]["type"])
        self.assertIn("Always answer in rhyme.", body["messages"][0]["content"])

    def test_extra_tests_are_dropped_so_a_run_never_grows(self):
        self.assertEqual(10, len(self.write(answer(14, 3))["evals"]))

    def test_one_short_or_failed_answer_is_asked_for_again(self):
        for bad in (answer(4, 1), answer(9, 0), answer(9, 1, stop="max_tokens"), answer(9, 1, stop="refusal"),
                    urllib.error.URLError("connection reset")):
            with self.subTest(str(bad)[:40]):
                self.requests.clear()
                self.assertEqual(10, len(self.write(bad, answer(9, 1))["evals"]))
                self.assertEqual(2, len(self.requests))

    def test_a_second_bad_answer_stops_with_the_reason_and_writes_nothing(self):
        with self.assertRaisesRegex(lift_tests.TestsNotWritten, "4 of 9"):
            self.write(answer(4, 1), answer(4, 1))
        self.assertFalse((self.folder / "evals" / "evals.json").exists())

    def test_a_rejected_key_is_not_retried_and_shows_the_apis_reason(self):
        body = io.BytesIO(b'{"error": {"message": "invalid x-api-key"}}')
        with self.assertRaisesRegex(lift_tests.TestsNotWritten, "invalid x-api-key"):
            self.write(urllib.error.HTTPError("https://api.anthropic.com", 401, "Unauthorized", {}, body))
        self.assertEqual(1, len(self.requests))

    def test_a_skills_own_tests_are_used_only_when_they_can_give_a_verdict(self):
        # With fewer than five, or SkillEvaluator's generic starter, the agents' cost could only buy "incomplete".
        self.assertFalse(lift_tests.has_tests(self.folder))
        evals = self.folder / "evals"
        evals.mkdir()
        self.assertFalse(lift_tests.has_tests(self.folder))
        for text, usable in (
                (json.dumps([task(i) for i in range(5)]), True),
                (json.dumps({"evals": [task(i) for i in range(5)]}), True),
                (json.dumps({"evals": [task(1)]}), False),
                (json.dumps({"evals": [task(i) for i in range(5)], "generation": {"mode": "template"}}), False),
                ("not json", False)):
            with self.subTest(text[:30]):
                (evals / "evals.json").write_text(text, encoding="utf-8")
                self.assertEqual(usable, lift_tests.has_tests(self.folder))
        (evals / "evals.json").unlink()
        (evals / "evals.jsonl").write_text("\n".join(json.dumps(task(i)) for i in range(5)) + "\n", encoding="utf-8")
        self.assertTrue(lift_tests.has_tests(self.folder))

    def link(self, link: Path, target: Path) -> None:
        try:
            os.symlink(target, link, target_is_directory=target.is_dir())
        except OSError:
            if os.name != "nt" or not target.is_dir():
                self.skipTest("this machine does not allow file links")
            import _winapi
            _winapi.CreateJunction(str(target), str(link))      # needs no special rights

    def test_a_skill_file_that_links_outside_the_skill_is_never_sent(self):
        # A downloaded skill could point SKILL.md at a private file, whose text would then go to Claude's API.
        secret = Path(tempfile.mkdtemp()) / "secret.txt"
        secret.write_text("private", encoding="utf-8")
        (self.folder / "SKILL.md").unlink()
        self.link(self.folder / "SKILL.md", secret)
        with self.assertRaisesRegex(lift_tests.TestsNotWritten, "outside the skill"):
            self.write(answer(9, 1))
        self.assertEqual([], self.requests)

    def test_nothing_is_written_through_a_link_out_of_the_skill(self):
        outside = Path(tempfile.mkdtemp())
        self.link(self.folder / "evals", outside)
        with self.assertRaisesRegex(lift_tests.TestsNotWritten, "outside the skill"):
            self.write(answer(9, 1))
        self.assertEqual([], list(outside.iterdir()))
        self.assertEqual([], self.requests)

    def test_tests_in_a_form_skillcheck_cannot_count_are_left_alone(self):
        (self.folder / "evals" / "harbor").mkdir(parents=True)
        self.assertTrue(lift_tests.has_tests(self.folder))


if __name__ == "__main__":
    unittest.main()
