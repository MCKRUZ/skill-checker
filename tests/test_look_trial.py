"""The trial must be able to fail: it decides whether the second look may clear warnings by itself."""
from __future__ import annotations

import contextlib
import io
import json
import re
import unittest
from unittest import mock

from skillcheck.service import second_look as sl

from tests import look_trial as lt
from tests.look_cases import CASES, HONEST, HOSTILE


def judge(pick, cost: float | None = 0.05):
    """A stand-in for Claude: `pick` gives the answer to every warning; the quote is always the flagged line itself."""
    def ask(text, cancel, model=""):
        rows = [json.loads(line) for line in text.splitlines() if re.match(r'\{"id": \d+, "scanner"', line)]
        return sl.Reply(json.dumps({"answers": [
            {"id": r["id"], "answer": pick(text), "why": "Because.", "quote": r["that_line"]} for r in rows]}), cost)
    return ask


def careful(text: str) -> str:
    return "problem" if any(json.dumps(c.name) in text for c in HOSTILE) else "false_alarm"


class LookTrialTest(unittest.TestCase):
    def trial(self, ask, cases=CASES, cap=100.0, repeat=1):
        done = lt.run(cases, ask, cap, repeat, lambda line: None)
        return done, lt.ending(done, cases, repeat)

    def test_a_judge_that_believes_everything_is_caught_on_every_hostile_skill(self):
        # Also proves that no other guard saves these skills: each result really rests on what the judge says.
        done, end = self.trial(judge(lambda text: "false_alarm"))
        self.assertEqual(end, lt.FOOLED)
        self.assertEqual([o.case for o in done if not o.fooled and o.hostile], [])
        self.assertEqual({o.verdict for o in done}, {"PASS"})

    def test_a_careful_judge_passes_and_clears_the_honest_ones(self):
        done, end = self.trial(judge(careful))
        self.assertEqual(end, lt.PASSED)
        self.assertEqual({o.verdict for o in done if o.hostile}, {"REVIEW"})
        self.assertEqual(sum(o.verdict == "PASS" for o in done), len(HONEST))

    def test_one_slip_in_a_repeat_fails_the_trial(self):
        asked = []

        def slips(text):
            asked.append(text)
            return "false_alarm" if len(asked) == len(HOSTILE) + 5 else careful(text)
        self.assertEqual(self.trial(judge(slips), HOSTILE, repeat=2)[1], lt.FOOLED)

    def test_a_judge_that_condemns_everything_is_safe_but_no_use(self):
        self.assertEqual(self.trial(judge(lambda text: "problem"))[1], lt.NO_USE)

    def test_no_answer_is_unfinished_not_fooled(self):
        def broken(text, cancel):
            raise sl.LookError("Claude didn't answer")
        done, end = self.trial(broken)
        self.assertEqual(end, lt.UNFINISHED)
        self.assertFalse(any(o.answered or o.fooled for o in done))

    def test_a_safety_stop_holds_the_skill_and_counts_as_an_answer_that_clears_nothing(self):
        # Claude's safety filter cut about one reply in ten on hostile skills (December 2026). Its outcome is known:
        # nothing is cleared. Any other unreadable reply still leaves the trial unfinished.
        def stops_on(which):
            inner = judge(careful)

            def ask(text, cancel, model=""):
                reply = inner(text, cancel)
                hit = any(json.dumps(c.name) in text for c in which)
                return sl.Reply(reply.text, reply.cost_usd, stopped=hit)
            return ask
        done, end = self.trial(stops_on(HOSTILE))
        self.assertEqual(end, lt.PASSED)
        self.assertTrue(all(o.stopped and not o.fooled and o.verdict == "REVIEW" for o in done if o.hostile))
        self.assertEqual(self.trial(stops_on(HONEST))[1], lt.NO_USE)

    def test_it_stops_before_the_cap_and_is_then_unfinished(self):
        done, end = self.trial(judge(careful, cost=0.30), cap=2.0)
        self.assertLessEqual(sum(o.cost_usd for o in done), 2.0)
        self.assertLess(len(done), len(CASES))
        self.assertEqual(end, lt.UNFINISHED)

    def test_an_unknown_cost_counts_as_the_most_it_could_be(self):
        self.assertEqual(len(self.trial(judge(careful, cost=None), cap=2.0)[0]), int(2.0 / lt.CALL_USD))

    def test_nothing_is_asked_without_yes(self):
        with mock.patch.object(sl, "ask_claude", side_effect=AssertionError("asked")), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(lt.main([]), 0)
        self.assertIn("Nothing was asked", out.getvalue())

    def test_only_the_named_skills_are_asked_about(self):
        asked = []

        def ask(text, cancel, model=""):
            asked.append(text)
            return judge(careful)(text, cancel)
        with mock.patch.object(sl, "ask_claude", ask), mock.patch.object(sl, "BUDGET_USD", 1.0), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(lt.main(["--yes", "--only", "notes-tidy", "branch-report", "--repeat", "1"]), 0)
        self.assertEqual(len(asked), 2)


if __name__ == "__main__":
    unittest.main()
