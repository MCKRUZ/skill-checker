"""What becomes of the second look's answers: kept per version, shown on the finding, and allowed to clear a warning
only on a skill its owner surely made. A wrong turn here would let a skill pass that a person should have read."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from skillcheck import claude_code
from skillcheck.adapters import ALL_ADAPTERS
from skillcheck.adapters.base import Adapter
from skillcheck.models import Finding
from skillcheck.service import checks as checks_module
from skillcheck.service.api import Service
from skillcheck.service.briefs import collect_findings
from skillcheck.service.protocol import ApiError, Channel
from skillcheck.service.second_look import LookError, Reply

from tests.test_make_improve import GOOD_SKILL_MD, Sink

SCRIPT = "const { execFileSync } = require('child_process');\nexecFileSync('git', ['status']);\n"
PROOF = "execFileSync('git', ['status']);"


class Scanner(Adapter):
    """Warns about every .js file."""
    kind = "security"
    severity = "critical"

    def __init__(self, name: str, quiet: bool = False) -> None:
        self.id = self.display = name
        self.quiet = quiet

    def run(self, skill, ctx):
        r = self.new_run()
        if not self.quiet:
            r.findings = [Finding(self.id, self.severity, "Runs a program", "code_execution", rule="exec",
                                  file=p.name, line=1)
                          for p in sorted(Path(skill.path).glob("*.js"))]
        return r


class LooksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-looks-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.sink = Sink()
        self.service = Service(Channel(self.sink), home=self.tmp / "home", makers=[], claude_home=self.tmp / "user")
        self.addCleanup(self.service.store.close)
        self.service.settings.update({"skip": [a.id for a in ALL_ADAPTERS], "llm": True, "second_look_auto": True,
                                      "github_names": ["sam"]})
        self.api = self.service.handlers()
        self.scanners = [Scanner("one"), Scanner("two", quiet=True)]
        real = checks_module.recipe_adapters
        checks_module.recipe_adapters = lambda folder: self.scanners
        self.addCleanup(setattr, checks_module, "recipe_adapters", real)
        self.asked: list[str] = []
        self.answers = lambda n: [{"id": i + 1, "answer": "false_alarm", "why": "It only runs git status.",
                                   "quote": PROOF} for i in range(n)]
        self.service.checks.looks.ask = self.ask
        self.skill = self.add()

    def ask(self, text: str, cancel, model: str = "") -> Reply:
        self.asked.append(text)
        return Reply(json.dumps({"answers": self.answers(text.count('"scanner": '))}), 0.25)

    def add(self, name: str = "first", **files: str) -> str:
        src = self.tmp / "src" / name
        src.mkdir(parents=True, exist_ok=True)
        (src / "SKILL.md").write_text(GOOD_SKILL_MD.replace("weak-skill", name), encoding="utf-8")
        for file, text in ({"run": SCRIPT} | files).items():
            (src / f"{file}.js").write_text(text, encoding="utf-8")
        return self.service.workspace.import_source(str(src))[0]["id"]

    def mine(self, kind: str = "made") -> None:
        ref = self.service.workspace.skill(self.skill)["origin_ref"]
        self.api["skills.set_source"]({"ref": ref, "kind": kind})

    def check(self, **options) -> dict:
        self.api["checks.start"]({"skill_id": self.skill, "options": options})
        self.service.jobs.wait_all(timeout=30)
        return self.service.store.all("SELECT * FROM checks ORDER BY rowid")[-1]

    def result(self, check: dict) -> dict:
        return self.service.checks.report(check["id"])["report"]["results"][0]

    def looks(self, check: dict) -> list[dict]:
        return [f["look"] for r in self.result(check)["runs"] for f in r["findings"]]

    def verdict(self, check: dict) -> str:
        return self.service.checks.get(check["id"])["verdict"]

    def test_a_proved_false_alarm_on_your_own_skill_stops_counting_and_the_scanners_verdict_stays_on_show(self):
        self.mine()
        check = self.check()
        look, = self.looks(check)
        self.assertEqual((True, "false_alarm", PROOF, 2),
                         (look["cleared"], look["answer"], look["quote"], look["line"]))
        self.assertEqual("PASS", self.verdict(check))
        self.assertEqual(("REVIEW", 1, 0), tuple(check["scores"][k] for k in (
            "verdict_without_marks", "looked_findings", "checked_findings")))
        self.assertIn("second look", " ".join(check["reasons"]))
        self.assertEqual({"status": "done", "note": "", "asked": 1, "cost_usd": 0.25},
                         self.result(check)["second_look"])
        self.assertEqual([], collect_findings(self.service.checks.report(check["id"])["report"]))

    def test_on_any_other_skill_it_only_suggests_until_you_say_you_made_it(self):
        check = self.check()
        look, = self.looks(check)
        self.assertEqual((False, "owner", "REVIEW"), (look["cleared"], look["held_by"], self.verdict(check)))
        out = self.api["looks.mine"]({"check_id": check["id"]})
        self.assertEqual("PASS", out["check"]["verdict"])
        self.assertEqual("approved", self.service.workspace.skill(self.skill)["stage"])
        self.mine("downloaded")              # and it goes back if you change your mind on the Skills page
        self.assertEqual("REVIEW", self.verdict(check))
        self.assertEqual(1, len(self.asked))

    def test_the_label_made_because_no_copy_was_found_is_not_proof(self):
        ref = self.service.workspace.skill(self.skill)["origin_ref"]
        self.service.provenance._save(ref, {"kind": "made", "source": "", "url": "", "reason": "No copy found"}, False)
        self.assertEqual("REVIEW", self.verdict(self.check()))

    def test_clearing_is_on_for_a_new_user_since_the_trial_passed(self):
        fresh = Service(Channel(Sink()), home=self.tmp / "fresh", makers=[], claude_home=self.tmp / "user")
        self.addCleanup(fresh.store.close)
        self.assertIs(True, fresh.settings.get("second_look_auto"))

    def test_nothing_is_cleared_while_the_setting_is_off(self):
        self.service.settings.update({"second_look_auto": False})
        self.mine()
        check = self.check()
        self.assertEqual(("off", "REVIEW"), (self.looks(check)[0]["held_by"], self.verdict(check)))

    def test_two_scanners_on_one_spot_are_not_cleared(self):
        self.mine()
        self.scanners = [Scanner("one"), Scanner("two")]
        check = self.check()
        self.assertEqual({("guard", False)}, {(k["held_by"], k["cleared"]) for k in self.looks(check)})
        self.assertEqual("BLOCK", self.verdict(check))

    def test_only_a_false_alarm_clears(self):
        self.mine()
        for answer in ("expected", "problem", "unsure"):
            with self.subTest(answer):
                self.answers = lambda n, a=answer: [{"id": 1, "answer": a, "why": "Because.", "quote": PROOF}]
                self.add(run=SCRIPT + f"// {answer}\n")
                check = self.check()
                self.assertEqual((answer, False, "REVIEW"), (self.looks(check)[0]["answer"],
                                                             self.looks(check)[0]["cleared"], self.verdict(check)))

    def test_an_answer_is_asked_for_once_and_again_when_anything_changes(self):
        self.mine()
        self.check(), self.check()
        self.assertEqual(1, len(self.asked))
        self.add(other=SCRIPT)
        self.check()
        self.assertEqual(2, len(self.asked))

    def test_your_count_it_anyway_outlives_edits_and_can_be_taken_back(self):
        self.mine()
        check = self.check()
        ref = {"check_id": check["id"], "findings": [{"tool": "one", "index": 0}]}
        out = self.api["looks.overrule"]({**ref, "count": True})
        self.assertEqual("REVIEW", out["check"]["verdict"])
        self.add(run=SCRIPT + "\n")
        later = self.check()
        self.assertEqual(("you", "REVIEW"), (self.looks(later)[0]["held_by"], self.verdict(later)))
        self.api["looks.overrule"]({**ref, "check_id": later["id"], "count": False})
        self.assertEqual(["PASS", "PASS"], [self.verdict(check), self.verdict(later)])

    def test_marking_one_warning_by_hand_leaves_the_second_looks_answers_in_place(self):
        self.mine()
        self.add(zed=SCRIPT + "// \u200b\n")      # invisible character: held, so only a person can clear it
        check = self.check()
        self.assertEqual("REVIEW", self.verdict(check))
        self.assertEqual([True, False], [bool(k.get("cleared")) for k in self.looks(check)])
        out = self.api["marks.add"]({"check_id": check["id"], "findings": [{"tool": "one", "index": 1}],
                                     "reason": "ok"})
        self.assertEqual(("PASS", 1, 1), (out["check"]["verdict"], out["check"]["scores"]["checked_findings"],
                                          out["check"]["scores"]["looked_findings"]))

    def test_a_failure_leaves_every_warning_counting_and_says_so(self):
        self.mine()

        def fail(error):
            def ask(text, cancel, model=""):
                raise error
            return ask
        for ask in (fail(LookError("no sign-in")), fail(OSError("boom")), lambda t, c, m="": Reply("all fine!")):
            self.service.checks.looks.ask = ask
            check = self.check()
            self.assertEqual(("done", "REVIEW"), (check["status"], self.verdict(check)))
            self.assertEqual("failed", self.result(check)["second_look"]["status"])
            self.assertTrue(self.result(check)["second_look"]["note"])

    def test_a_reply_cut_by_the_safety_filter_clears_nothing_says_so_and_keeps_its_cost(self):
        self.mine()
        good = json.dumps({"answers": self.answers(1)})
        for reply, says in ((Reply(good, 0.04, stopped=True), "safety filter"), (Reply("no json", 0.04), "read")):
            self.service.checks.looks.ask = lambda t, c, m="", r=reply: r
            check = self.check()
            look = self.result(check)["second_look"]
            self.assertEqual("REVIEW", self.verdict(check))
            self.assertEqual(("failed", 0.04), (look["status"], look["cost_usd"]))
            self.assertIn(says, look["note"])

    def test_a_warning_it_skipped_is_reported_and_asked_about_next_time(self):
        self.mine()
        self.answers = lambda n: []
        check = self.check()
        self.assertIn("1 of 1", self.result(check)["second_look"]["note"])
        self.assertEqual("REVIEW", self.verdict(check))
        self.check()
        self.assertEqual(2, len(self.asked))

    def test_claude_is_not_asked_with_ai_off_or_in_a_partial_check_or_with_nothing_serious(self):
        self.assertEqual("off", self.result(self.check(llm=False))["second_look"]["status"])
        self.check(only=["one"])
        self.scanners = [Scanner("one", quiet=True), Scanner("two", quiet=True)]
        self.assertEqual({}, self.result(self.check())["second_look"])
        self.assertEqual([], self.asked)

    def test_small_warnings_are_read_only_when_they_keep_the_skill_from_passing(self):
        self.mine()
        self.scanners[0].severity = "medium"
        self.assertEqual(("PASS", []), (self.verdict(self.check()), self.asked))
        self.add(**{f"r{i:02}": SCRIPT for i in range(11)})         # enough of them to bring the score under 70
        check = self.check()
        self.assertEqual((1, "PASS", "REVIEW"), (len(self.asked), self.verdict(check),
                                                 check["scores"]["verdict_without_marks"]))

    def test_bad_requests_are_refused(self):
        check = self.check()
        for p in ({"count": "yes"}, {}, {"count": True, "findings": [{"tool": "one", "index": 9}]}):
            with self.subTest(p), self.assertRaises(ApiError):
                self.api["looks.overrule"]({"check_id": check["id"], "findings": [{"tool": "one", "index": 0}], **p})


class SurelyMadeTest(unittest.TestCase):
    """Proof that the owner made a skill, from where it was imported."""
    setUp = LooksTest.setUp
    add, ask = LooksTest.add, LooksTest.ask

    def sure(self, origin_type: str, origin: dict) -> bool:
        return self.service.provenance.surely_made({"origin_ref": "x", "origin_type": origin_type, "origin": origin})

    def repo(self, url: str) -> dict:
        folder = self.tmp / "repos" / str(len(os.listdir(self.tmp)))
        shutil.rmtree(folder, True)
        (folder / ".git").mkdir(parents=True)
        (folder / ".git" / "config").write_text(f'[remote "origin"]\n\turl = {url}\n', encoding="utf-8")
        return {"via": "own", "path": str(folder)}

    def test_who_it_takes_for_the_owner(self):
        code = claude_code.SOURCE
        self.assertTrue(self.sure("made", {"type": "made"}))
        self.assertTrue(self.sure(code, self.repo("https://github.com/Sam/tool.git")))
        self.assertFalse(self.sure(code, self.repo("https://github.com/eve/tool.git")))
        self.assertFalse(self.sure(code, {"via": "own", "path": str(self.tmp)}))
        for via in ("plugin", "pack", "claude_ai", ""):
            self.assertFalse(self.sure(code, {**self.repo("https://github.com/sam/tool"), "via": via}), via)
        self.assertFalse(self.sure("github", {"owner": "sam", "repo": "tool"}))
        self.assertFalse(self.sure("local", {}))


if __name__ == "__main__":
    unittest.main()
