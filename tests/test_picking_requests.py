"""The picking test must ask a skill's versions the same requests, or their scores can't be compared.

On 2026-12-30 it wrote new requests on every run, so a rewrite that changed two words of a description "fell" from 100
to 63. Asked the same 10 requests twice each, the old and the new description did equally well."""
from __future__ import annotations

import itertools
import json
import unittest
from pathlib import Path
from unittest import mock

from skillcheck.adapters import Context, live
from skillcheck.models import Skill
import test_make_improve as making


class FakeLLM:
    """Writes different requests every time it is asked to, and picks the skill for each request that says so."""
    written = itertools.count(1)
    asked: list[str] = []
    ok = True

    def __init__(self, model: str) -> None:
        self.calls = 0

    def ask(self, prompt: str, max_tokens: int = 800) -> str:
        self.calls += 1
        if prompt.startswith("You write test prompts"):
            n = next(self.written)
            return json.dumps({"should": [f"pick {n}a", f"pick {n}b", f"pick {n}c"], "should_not": [f"skip {n}d", f"skip {n}e"]})
        request = prompt.split("User request: ")[1].split("\n")[0]
        self.asked.append(request)
        return json.dumps({"skill": "quiet" if request.startswith("pick") else "none"})


HEAD = "---\nname: quiet\ndescription: Use when asked to be quiet.\n"


class PickingCase(unittest.TestCase):
    def setUp(self) -> None:
        FakeLLM.asked = []
        patch = mock.patch.object(live, "LLM", FakeLLM)
        patch.start()
        self.addCleanup(patch.stop)


class TriggerTestTest(PickingCase):
    def run_on(self, frontmatter: dict, earlier: list | None = None):
        skill = Skill(name="quiet", path=Path("quiet"), frontmatter={"description": "Be quiet.", **frontmatter}, body="")
        ctx = Context(out_dir=Path("."), llm=True, routing_requests=earlier or [])
        runs, meta = live.TriggerTest().run_library([skill], ctx)
        return next(iter(runs.values())), meta

    def test_requests_from_an_earlier_check_are_asked_again_instead_of_new_ones(self):
        earlier = [("pick the same", True), ("skip the same", False)]
        run, meta = self.run_on({}, earlier)
        self.assertEqual(FakeLLM.asked, ["pick the same", "skip the same"])
        self.assertEqual(meta["llm_calls"], 2)
        self.assertEqual((run.score, run.metrics["recall"], run.metrics["false_triggers"]), (100.0, "1/1", "0/1"))

    def test_a_skill_only_the_user_can_start_is_not_tested(self):
        # Claude never sees its description. A score of 20 for it told the improver to rewrite the description.
        run, meta = self.run_on({"disable-model-invocation": True})
        self.assertEqual((run.status, run.score, run.findings), ("skipped", None, []))
        self.assertEqual(meta["llm_calls"], 0)


class RecheckTest(PickingCase):
    job = making.MakeImproveTest.job

    def setUp(self) -> None:
        super().setUp()
        making.MakeImproveTest.setUp(self)
        s = self.service.settings
        s.update({"skip": [t for t in s.get("skip") if t != "trigger-test"], "llm": True})
        self.src = self.tmp / "src2" / "quiet"
        self.src.mkdir(parents=True)
        self.write(self.src, "Be quiet.")
        self.quiet = self.service.workspace.import_source(str(self.src))[0]
        maker = making.ScriptedMaker("rewriter", lambda folder: self.write(folder, "Stay quiet."))
        self.service.improver._makers = lambda: [maker]

    @staticmethod
    def write(folder: Path, body: str) -> None:
        (folder / "SKILL.md").write_text(f"{HEAD}---\n{body}\n", encoding="utf-8")

    def requests_of_a_check(self, version_id: str) -> list[str]:
        FakeLLM.asked = []
        self.service.checks.run(self.job(), version_id)
        return FakeLLM.asked

    def test_an_improved_version_gets_the_requests_its_original_got(self):
        v1 = self.service.workspace.latest_version(self.quiet["id"])["id"]
        first = self.requests_of_a_check(v1)
        v2 = self.service.improver.improve(self.job(), v1, "rewriter", "")["to_version_id"]
        self.assertEqual(len(first), 5)
        self.assertEqual(self.requests_of_a_check(v2), first)
        self.assertEqual(self.requests_of_a_check(v1), first)

    def test_a_version_checked_on_other_requests_goes_back_to_its_originals(self):
        # Every version checked before this fix has requests of its own.
        v1 = self.service.workspace.latest_version(self.quiet["id"])["id"]
        first = self.requests_of_a_check(v1)
        v2 = self.service.improver.improve(self.job(), v1, "rewriter", "")["to_version_id"]
        with mock.patch.object(self.service.checks, "picking_requests", return_value=[]):
            self.assertNotEqual(self.requests_of_a_check(v2), first)
        self.assertEqual(self.requests_of_a_check(v2), first)

    def test_a_skill_changed_at_its_source_gets_new_requests(self):
        # Someone else rewrote it, perhaps for another job, so the old requests may no longer describe it.
        first = self.requests_of_a_check(self.service.workspace.latest_version(self.quiet["id"])["id"])
        self.write(self.src, "Something else.")
        self.service.workspace.import_source(str(self.src))
        second = self.requests_of_a_check(self.service.workspace.latest_version(self.quiet["id"])["id"])
        self.assertEqual(len(second), 5)
        self.assertNotEqual(second, first)

if __name__ == "__main__":
    unittest.main()
