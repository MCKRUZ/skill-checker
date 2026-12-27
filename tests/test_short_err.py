"""When Claude fails, the person sees why. Claude Code prints a harmless warning on stderr about a model newer than it
is, on runs that work too (seen December 2026), and that warning must not stand in for the reason."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skillcheck.runner import ProcResult, short_err
from skillcheck.service import makers, second_look

WARNING = '[claude-code:unrecognized_model] {"model":"claude-opus-5-6","query_source":"sdk"}\n'
# the shape of a real reply that ran into its spending cap
CAPPED = json.dumps({"type": "result", "subtype": "error_max_budget_usd", "is_error": True, "total_cost_usd": 0.02,
                     "errors": ["Reached maximum budget ($0.50)"]})


def failed(stdout: str, stderr: str) -> ProcResult:
    return ProcResult(1, stdout, stderr, 1.0)


class ShortErrTest(unittest.TestCase):
    def test_the_reason_claude_gave_is_shown_not_the_warning(self):
        for stdout, stderr, want in (
                (CAPPED, WARNING, "Reached maximum budget ($0.50)"),
                (CAPPED, "", "Reached maximum budget ($0.50)"),
                (json.dumps({"type": "result", "is_error": True, "result": "Not signed in"}), WARNING, "Not signed in"),
                (json.dumps({"type": "result", "is_error": True, "subtype": "error_max_turns"}), WARNING,
                 "error_max_turns"),
                ("Error: over the cap", WARNING, "Error: over the cap"),
                ("", WARNING + "no credit\n", "no credit")):
            with self.subTest(want=want, stdout=stdout):
                self.assertEqual(want, short_err(failed(stdout, stderr)))

    def test_other_failures_read_as_before(self):
        for stdout, stderr, want in (
                ("report", "real error", "real error"), ("only output", "", "only output"), ("", "", "exit code 1"),
                (json.dumps({"is_error": True, "errors": ["a scanner's field"]}), "scanner crashed", "scanner crashed"),
                ("", WARNING, WARNING.strip())):
            with self.subTest(want=want):
                self.assertEqual(want, short_err(failed(stdout, stderr)))

    def test_a_second_look_says_it_hit_its_cap(self):
        with mock.patch.object(second_look, "stream", lambda *a, **k: failed(CAPPED, WARNING)), \
                mock.patch.object(second_look, "which", lambda n: "claude"), \
                self.assertRaisesRegex(second_look.LookError, r"^Claude didn't answer: Reached maximum budget"):
            second_look.ask_claude("the prompt", model="claude-opus-5-6")

    def test_a_maker_that_got_no_result_does_not_blame_the_model(self):
        with tempfile.TemporaryDirectory(prefix="skillcheck-err-") as folder, \
                mock.patch.object(makers, "stream", lambda *a, **k: failed("", WARNING)):
            made = makers.ClaudeMaker().make(makers.MakeRequest(Path(folder), "b", "improve", ""))
        self.assertEqual("claude exited with code 1", made.error)


if __name__ == "__main__":
    unittest.main()
