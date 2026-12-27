"""Whole answers from Claude Code's own eval. Its results keep only what each judge was shown, and it deletes the run
transcripts that hold the rest, so a helper in the sealed box keeps them and takes each run's final answer out.

The transcript shape (a "result" event carrying the final answer) is the one claude plugin eval 2.1.353 wrote in the
sealed box's free practice run on 2026-12-26."""
from __future__ import annotations

import importlib.util
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from skillcheck import plugin_eval
from skillcheck.sandbox import box
from skillcheck.service import answers
from test_plugin_eval import TASKS, alone, practice, results
from test_trials_tools import FakeBox, ToolTest

HELPER = Path(box.__file__).parent / "eval_answers.py"


def load_helper():
    spec = importlib.util.spec_from_file_location("eval_answers", HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def trace(answer: str | None) -> str:
    events = [{"type": "system", "subtype": "init", "model": "claude-sonnet-5-5"},
              {"type": "assistant", "message": {"content": [{"type": "text", "text": "thinking aloud"}]}}]
    if answer is not None:
        events.append({"type": "result", "subtype": "success", "is_error": False, "result": answer})
    return "\n".join(json.dumps(e) for e in events) + "\n"


def got(text: str, clipped: bool = False) -> dict:
    """One answer as the helper writes it to answers.json."""
    return {"text": text, "clipped": clipped}


class HelperTest(unittest.TestCase):
    """What runs inside the box. Nothing is started: the eval itself is stood in for."""

    def setUp(self):
        self.helper = load_helper()
        self.folder = Path(tempfile.mkdtemp(prefix="skillcheck-answers-"))
        self.addCleanup(__import__("shutil").rmtree, self.folder, True)
        self.cwd = os.getcwd()
        os.chdir(self.folder)
        self.addCleanup(os.chdir, self.cwd)

    def write_run(self, traces: dict[tuple[str, str], str | None]) -> None:
        cases = {}
        for (case, arm), answer in traces.items():
            path = self.folder / f"{case}-{arm}.jsonl"
            if answer != "missing":
                path.write_text(trace(answer), encoding="utf-8")
            cases.setdefault(case, {})[arm] = [{"tracePath": str(path), "graders": []}]
        (self.folder / "results.json").write_text(json.dumps(
            {"cases": [{"name": name, "arms": arms} for name, arms in cases.items()]}), encoding="utf-8")

    def run_helper(self, code: int = 0) -> tuple[int, dict | None]:
        with mock.patch.object(self.helper.subprocess, "run",
                               return_value=mock.Mock(returncode=code)) as started:
            rc = self.helper.main(["claude", "plugin", "eval", "plugin", "--json", "results.json"])
        self.assertEqual(started.call_args.args[0][-1], "--keep-temp", "without it the transcripts are deleted")
        out = self.folder / "answers.json"
        return rc, json.loads(out.read_text(encoding="utf-8")) if out.exists() else None

    def test_each_runs_final_answer_is_taken_from_its_transcript(self):
        self.write_run({("t01", "with"): "The whole memo", ("t01", "without"): "Another memo"})
        rc, answers = self.run_helper()
        self.assertEqual((rc, answers), (0, {"t01": {"with": got("The whole memo"), "without": got("Another memo")}}))

    def test_a_run_with_no_final_answer_or_no_transcript_is_left_out(self):
        self.write_run({("t01", "with"): None, ("t01", "without"): "missing", ("t02", "with"): "kept"})
        self.assertEqual(self.run_helper()[1], {"t02": {"with": got("kept")}})

    def test_a_long_answer_is_cut_so_the_file_stays_small_and_says_it_was(self):
        self.write_run({("t01", "with"): "é" * 200_000})
        kept = self.run_helper()[1]["t01"]["with"]
        self.assertLessEqual(len(json.dumps(kept["text"]).encode()), self.helper.FULL)
        self.assertTrue(kept["text"] and set(kept["text"]) == {"é"})
        self.assertIs(kept["clipped"], True)

    def test_the_evals_exit_code_passes_through_and_broken_results_write_nothing(self):
        for broken in ("{not json", '{"cases": [{"name": "t01", "arms": {"with": {"a": 1}}}]}'):
            with self.subTest(broken=broken):
                (self.folder / "results.json").write_text(broken, encoding="utf-8")
                self.assertEqual(self.run_helper(code=2), (2, None))


class ReadTest(ToolTest):
    """What skillcheck makes of answers.json. It comes from the box, so anything odd in it is ignored, never trusted."""

    def score(self, report: dict, answers: object = None) -> dict:
        files = {"results.json": report, **({} if answers is None else {"answers.json": answers})}
        fake = self.use(FakeBox(files))
        fake.rehearsal = {"files": {"results.json": practice()}}
        out = plugin_eval.score(self.folder, "my-skill", TASKS, key="sk", model="claude-sonnet-5-5", limit_usd=2.0,
                                cancel=threading.Event(), step=self.steps.append)
        self.job = fake.jobs[1]["job"]
        return out

    def test_the_helper_goes_into_the_box_and_its_file_comes_back(self):
        self.score(results(("11", "11"), ("11", "11")))
        self.assertEqual(["python", "-I", "eval_answers.py", "claude", "plugin", "eval"], self.job.command[:6])
        self.assertEqual(self.job.files["eval_answers.py"], HELPER.read_bytes())
        self.assertIn("answers.json", self.job.outputs)

    def test_whole_answers_replace_what_the_judge_was_shown(self):
        out = self.score(results(("11", "11"), ("11", "11")),
                         {"t01": {"with": got("The whole memo"), "without": got("Another memo")}})
        first, second = out["tasks"]
        self.assertEqual((first["with"]["answer"], first["with"]["whole"]), ("The whole memo", True))
        self.assertEqual(first["without"]["answer"], "Another memo")
        self.assertEqual((second["with"]["answer"], second["with"]["whole"]), ("the answer", False),
                         "a run with no whole answer keeps the judge's excerpt, and says so")

    def test_an_answers_file_of_the_wrong_shape_is_ignored(self):
        for bad in ([], {"t01": "flat"}, {"t01": {"with": 5}}, {"t01": {"with": "bare text"}},
                    {"t01": {"with": {"text": 5}}}, {"t01": {"sideways": got("x")}}, "nope"):
            with self.subTest(bad=bad):
                out = self.score(results(("11", "11"), ("11", "11")), bad)
                self.assertEqual({t["with"]["answer"] for t in out["tasks"]}, {"the answer"})

    def test_an_answers_file_built_to_break_the_reader_is_ignored(self):
        out = self.score(results(("11", "11"), ("11", "11")), b"[" * 5000 + b"]" * 5000)
        self.assertEqual(out["tasks"][0]["with"]["whole"], False)

    def test_a_whole_answer_is_cut_to_the_same_size_as_any_other(self):
        out = self.score(results(("11", "11"), ("11", "11")), {"t01": {"with": got("x" * 500_000)}})
        kept = out["tasks"][0]["with"]
        self.assertEqual((len(kept["answer"]), kept["clipped"]), (plugin_eval.FULL, True))

    def test_an_answer_the_helper_cut_is_stored_as_clipped(self):
        """Wide characters: the helper cuts this to fit, and what is left fits skillcheck's own cap, so only the
        helper's word says the end is gone."""
        helper = load_helper()
        work = Path(tempfile.mkdtemp(prefix="skillcheck-answers-"))
        self.addCleanup(__import__("shutil").rmtree, work, True)
        (work / "t.jsonl").write_text(trace("é" * 200_000), encoding="utf-8")
        (work / "results.json").write_text(json.dumps(
            {"cases": [{"name": "t01", "arms": {"with": [{"tracePath": str(work / "t.jsonl")}]}}]}), encoding="utf-8")
        cwd = os.getcwd()
        os.chdir(work)
        try:
            with mock.patch.object(helper.subprocess, "run", return_value=mock.Mock(returncode=0)):
                helper.main(["claude", "plugin", "eval"])
        finally:
            os.chdir(cwd)
        out = self.score(results(("11", "11"), ("11", "11")), (work / "answers.json").read_bytes())
        stored, rows = answers.split("tr_1", out)
        self.assertIs(stored["tasks"][0]["with"]["clipped"], True)
        self.assertEqual(rows[0]["text"], out["tasks"][0]["with"]["answer"], "skillcheck's cap took nothing more")
        self.assertNotIn("clipped", stored["tasks"][0]["without"])

    def test_the_no_skill_run_keeps_whole_answers_too(self):
        fake = self.use(FakeBox({"results.json": alone("10"), "answers.json": {"t01": {"with": got("No-skill memo")}}}))
        fake.rehearsal = {"files": {"results.json": alone("11")}}
        out = plugin_eval.baseline(TASKS, key="sk", model="claude-sonnet-5-5", limit_usd=2.0,
                                   cancel=threading.Event(), step=self.steps.append)
        self.assertEqual(fake.jobs[1]["job"].command[:3], ["python", "-I", "eval_answers.py"])
        self.assertEqual(out["tasks"][0]["without"]["answer"], "No-skill memo")


if __name__ == "__main__":
    unittest.main()
