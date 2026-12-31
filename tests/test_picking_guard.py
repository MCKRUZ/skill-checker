"""Improve must not leave a skill with a description Claude picks it by less often than the old one.

On 2026-12-30 a rewrite of arch-ai-systems lost a request the old description handled 10 times in 10 (the new one: 3).
Every other change it made was fine, so only the description goes back."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from skillcheck.adapters import live
from skillcheck.models import Skill
from skillcheck.service import picking
import test_make_improve as making

REQUESTS = [("be quiet please", True), ("write a song", False)]


class FakeLLM:
    """Picks the skill for "be quiet" only if its description says hush. `flaky` makes every nth answer wrong."""
    ok = True
    calls = 0
    flaky = 0
    broken = False

    def __init__(self, model: str) -> None:
        pass

    def ask(self, prompt: str, max_tokens: int = 800) -> str:
        cls = type(self)
        if cls.broken:
            raise RuntimeError("no connection")
        if prompt.startswith("You write test prompts"):
            return json.dumps({"should": [REQUESTS[0][0]], "should_not": [REQUESTS[1][0]]})
        cls.calls += 1
        catalog, request = prompt.split("User request: ")
        right = "- quiet: " in catalog and "hush" in catalog and request.startswith("be quiet")
        if cls.flaky and cls.calls % cls.flaky == 0:
            right = not right
        return json.dumps({"skill": "quiet" if right else "none"})


class Faked(unittest.TestCase):
    def setUp(self) -> None:
        FakeLLM.calls, FakeLLM.flaky, FakeLLM.broken = 0, 0, False
        for module in (live, picking):
            patch = mock.patch.object(module, "LLM", FakeLLM)
            patch.start()
            self.addCleanup(patch.stop)


def skill(description: str) -> Skill:
    return Skill(name="quiet", path="quiet", frontmatter={"name": "quiet", "description": description})


class LostRequestsTest(Faked):
    def test_a_request_only_the_old_description_handles_is_lost(self):
        self.assertEqual(picking.lost_requests(skill("hush"), skill("other"), REQUESTS, "m"), ["be quiet please"])

    def test_a_request_neither_handles_is_not_lost(self):
        self.assertEqual(picking.lost_requests(skill("x"), skill("other"), REQUESTS, "m"), [])

    def test_a_good_rewrite_never_asks_about_the_old_one(self):
        self.assertEqual(picking.lost_requests(skill("hush"), skill("hush now"), REQUESTS, "m"), [])
        self.assertEqual(FakeLLM.calls, len(REQUESTS) * picking.TRIES)

    def test_one_odd_answer_in_five_loses_nothing(self):
        FakeLLM.flaky = 5
        self.assertEqual(picking.lost_requests(skill("hush"), skill("hush now"), REQUESTS, "m"), [])


class RestoreTest(unittest.TestCase):
    NEW = "---\nname: q\ndescription: >-\n  new words\n  go here\nwhen_to_use: later\nuser-invocable: false\n---\n# Body\n---\nend\n"

    def test_only_the_description_goes_back(self):
        self.assertEqual(picking.with_description_of("---\nname: q\ndescription: old words\n---\nold body\n", self.NEW),
                         "---\nname: q\ndescription: old words\nuser-invocable: false\n---\n# Body\n---\nend\n")

    def test_an_old_description_that_broke_the_yaml_goes_back_quoted(self):
        text = picking.with_description_of("---\ndescription: for LLMs: calls \"x\"\n---\n", self.NEW)
        self.assertIn('\ndescription: "for LLMs: calls \\"x\\""\n', text)

    def test_a_folded_description_goes_back_whole(self):
        old = "---\ndescription: >\n  one: two\n  three\nname: q\n---\n"
        self.assertIn("name: q\ndescription: >\n  one: two\n  three\nuser-invocable", picking.with_description_of(old, self.NEW))


class GuardTest(Faked):
    job = making.MakeImproveTest.job
    OLD = "---\nname: quiet\ndescription: Use to hush.\n---\nBe quiet.\n"

    def setUp(self) -> None:
        super().setUp()
        making.MakeImproveTest.setUp(self)
        s = self.service.settings
        s.update({"skip": [t for t in s.get("skip") if t != "trigger-test"], "llm": True})

    def improve(self, old: str, new: str, newline: str = "\n") -> tuple[dict, str]:
        src = self.tmp / "src2" / "quiet"
        src.mkdir(parents=True)
        (src / "SKILL.md").write_text(old, encoding="utf-8", newline=newline)
        maker = making.ScriptedMaker("rewriter", lambda f: (f / "SKILL.md").write_text(new, encoding="utf-8", newline=newline))
        self.service.improver._makers = lambda: [maker]
        row = self.service.workspace.import_source(str(src))[0]
        version = self.service.workspace.latest_version(row["id"])
        self.service.checks.run(self.job(), version["id"])
        made = self.service.improver.improve(self.job(), version["id"], "rewriter", "")
        after = self.service.workspace.latest_version(row["id"])
        return made, (Path(after["path"]) / "SKILL.md").read_bytes().decode()

    def test_a_worse_description_goes_back_and_the_other_edits_stay(self):
        made, text = self.improve(self.OLD, "---\nname: quiet\ndescription: Silence.\n---\nStay quiet.\n")
        self.assertEqual(made["status"], "done")
        self.assertEqual(text, "---\nname: quiet\ndescription: Use to hush.\n---\nStay quiet.\n")
        self.assertIn("put the old description back", made["summary"])

    def test_nothing_is_saved_when_the_worse_description_was_the_only_change(self):
        for newline in ("\n", "\r\n"):
            with self.subTest(repr(newline)):
                self.setUp()
                made, _ = self.improve(self.OLD, self.OLD.replace("Use to hush", "Silence"), newline)
                self.assertEqual((made["status"], made["to_version_id"]), ("no_change", None))

    def test_a_description_that_works_as_well_is_kept(self):
        made, text = self.improve(self.OLD, self.OLD.replace("Use to hush", "Use when asked to hush"))
        self.assertEqual(made["status"], "done")
        self.assertIn("Use when asked to hush", text)

    def test_a_description_that_could_not_be_tested_goes_back(self):
        new = "---\nname: quiet\ndescription: Hush, hush.\n---\nStay quiet.\n"
        with mock.patch.object(picking, "pick", side_effect=RuntimeError("no connection")):
            made, text = self.improve(self.OLD, new)
        self.assertIn("Use to hush.", text)
        self.assertIn("could not be tested", made["summary"])

    def test_a_skill_only_the_user_starts_is_not_tested(self):
        # It has no requests of its own, but an older check may have left some.
        old = self.OLD.replace("---\nBe", "disable-model-invocation: true\n---\nBe")
        with mock.patch.object(self.service.checks, "picking_requests", return_value=REQUESTS):
            made, text = self.improve(old, old.replace("Use to hush", "Silence"))
        self.assertIn("Silence", text)

    def test_a_rewrite_that_lost_its_frontmatter_is_discarded(self):
        made, _ = self.improve(self.OLD, "Be quiet.\n")
        self.assertEqual(made["status"], "error")


if __name__ == "__main__":
    unittest.main()
