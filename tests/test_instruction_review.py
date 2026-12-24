"""Review with Claude for instruction files: free checks, the evidence pack, checking replies, the steps and the
spending cap, decisions, applying and undoing. Claude is replaced by a stand-in, so nothing is spent."""
from __future__ import annotations

import io
import json
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

from skillcheck import claude_models as cm
from skillcheck.service import review_cost, review_pack
from skillcheck.service.file_changes import FileChanges
from skillcheck.service.instruction_review import USER, InstructionReview
from skillcheck.service.jobs import Jobs
from skillcheck.service.memory import Memory
from skillcheck.service.protocol import ApiError, Channel
from skillcheck.service.review_apply import new_texts
from skillcheck.service.review_pieces import ReviewFile, cut, free_checks
from skillcheck.runner import ProcResult
from skillcheck.service.review_runs import Run, RunError, read_result, read_review
from skillcheck.service.settings import Settings
from skillcheck.service.store import Store

CLAUDE_MD = """# Global

Intro line.

## Testing

Run tests with `python -m pytest`, never the pytest.exe launcher on this machine.

```md
## not a heading inside code
```

## Old tools

Use the bifrost server for every web fetch you make in any session.
"""
RULE = """## Style

Run tests with `python -m pytest`, never the pytest.exe launcher on this machine.
"""


class FakeInsights:
    def reports(self) -> dict:
        return {"reports": [{"file": "report-2026-12-16-114315.html"}]}

    def report(self, file: str) -> dict:
        return {"html": "<html><style>x{}</style><body><h1>Friction</h1><p>buggy first versions: 16</p></body></html>"}

    def outcomes(self) -> dict:
        return {"friction": {"buggy_code": 16}}


class PiecesTest(unittest.TestCase):
    def test_pieces_cut_at_headings_outside_code_and_join_back_exactly(self) -> None:
        pieces = cut(ReviewFile("CLAUDE.md", "x", CLAUDE_MD, "every session", True), 0)
        self.assertEqual([p["heading"] for p in pieces], ["# Global", "## Testing", "## Old tools"])
        self.assertEqual("".join(p["text"] for p in pieces), CLAUDE_MD)

    def test_a_line_repeated_in_two_files_is_found(self) -> None:
        free = free_checks([ReviewFile("CLAUDE.md", "a", CLAUDE_MD, "every session", True),
                            ReviewFile("rules/style.md", "b", RULE, "every session", True)])
        self.assertEqual(len(free["repeats"]), 1)
        self.assertEqual(free["repeats"][0]["files"], ["CLAUDE.md", "rules/style.md"])


class ReviewTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.home = self.tmp / "home"
        claude = self.home / ".claude"
        (claude / "rules").mkdir(parents=True)
        (claude / "CLAUDE.md").write_text(CLAUDE_MD, encoding="utf-8")
        (claude / "rules" / "style.md").write_text(RULE, encoding="utf-8")
        (claude / ".credentials.json").write_text('{"token": "SECRET-CREDENTIAL-123"}', encoding="utf-8")
        (claude / "settings.json").write_text(json.dumps({"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
            {"type": "command", "command": "guard.py --api-key sk-ant-SECRETKEY1234567890"}]}]}}), encoding="utf-8")
        log = claude / "projects" / "C--p" / "s.jsonl"
        log.parent.mkdir(parents=True)
        log.write_text('{"message": "SESSION-LOG-TEXT"}', encoding="utf-8")
        self.store = Store(self.tmp / "app" / "app.db")
        self.settings = Settings(self.store)
        self.jobs = Jobs(Channel(io.StringIO()))
        self.memory = Memory(self.home, FileChanges(self.store, self.tmp / "app"), self.tmp / "no-managed.md")
        self.prompts: list[tuple[str, tuple, str]] = []
        self.replies: dict[str, Run] = {}
        self.review = InstructionReview(self.store, self.settings, self.jobs, self.memory, FakeInsights(),
                                        self.tmp / "app", run=self._run)

    def tearDown(self) -> None:
        self.jobs.wait_all()
        self.store.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, prompt, folder, tools, model, budget, cancel) -> Run:
        step = "research" if "WebSearch" in tools else "check" if "checking another model" in prompt else \
            "talk" if "The owner says" in prompt else "review"
        self.prompts.append((step, tools, model))
        reply = self.replies.get(step)
        if reply is None:
            raise RunError(f"no {step} reply", 0.1)
        return reply

    def _pieces(self) -> dict[str, dict]:
        free = free_checks(self.review._files(USER))
        return {p["heading"]: p for p in free["pieces"]}

    def _review_reply(self) -> Run:
        p = self._pieces()
        rows = [{"piece": p["# Global"]["id"], "rec": "keep", "title": "Intro", "advice": "Fine.",
                 "confidence": "High", "evidence": [{"source": "files/CLAUDE.md", "quote": "Intro line."}]},
                {"piece": p["## Testing"]["id"], "rec": "remove", "title": "Tests", "advice": "Repeated in style.md.",
                 "confidence": "Verified", "evidence": [{"source": "files/CLAUDE.md", "quote": "made up words"}]},
                {"piece": p["## Old tools"]["id"], "rec": "change", "title": "Old tools",
                 "advice": "bifrost is retired.", "confidence": "Moderate",
                 "proposed": "## Old tools\n\nUse donsetch for plain web pages.",
                 "evidence": [{"source": "../../.credentials.json", "quote": "SECRET"}]},
                {"piece": "9.9", "rec": "keep"},
                {"rec": "new", "target": "rules/style.md", "after": p["## Style"]["id"], "title": "Try it first",
                 "proposed": "## Try your work\n\nUse what you built before handing it over.", "advice": "Gap."}]
        return Run(json.dumps({"summary": "Mostly good.", "pieces": rows}), 1.25, False)

    def _check_reply(self, items_first_id: str) -> Run:
        return Run(json.dumps({"checks": [{"item": items_first_id, "verdict": "corrected", "note": "Fixed wording.",
                                           "fix": {"advice": "Fine, and short."}}]}), 0.5, False)

    def _done(self) -> dict:
        self.replies.update({"research": Run("Keep it short [https://code.claude.com/docs/en/memory]", 0.4, False),
                             "review": self._review_reply(),
                             "check": self._check_reply(self._pieces()["# Global"]["id"])})
        job = self.review.start(USER)
        self.jobs.wait_all(30)
        self.assertEqual(self.jobs.get(job["id"]).status, "done", self.jobs.get(job["id"]).error)
        return self.review.latest(USER)

    def test_the_pack_holds_evidence_but_never_credentials_session_logs_or_keys(self) -> None:
        view = self._done()
        pack = self.tmp / "app" / "reviews" / view["review"]["id"] / "pack"
        everything = "".join(f.read_text(encoding="utf-8") for f in pack.rglob("*") if f.is_file())
        for secret in ("SECRET-CREDENTIAL-123", "SESSION-LOG-TEXT", "SECRETKEY1234567890"):
            self.assertNotIn(secret, everything)
        self.assertIn("guard.py", (pack / "hooks.md").read_text(encoding="utf-8"))
        self.assertIn("buggy first versions: 16", (pack / "usage-report.md").read_text(encoding="utf-8"))
        self.assertNotIn("<style>", review_pack.report_text("<style>x</style><p>a</p>"))

    def test_a_review_runs_research_then_review_then_an_independent_check(self) -> None:
        view = self._done()
        self.assertEqual([s for s, _, _ in self.prompts], ["research", "review", "check"])
        self.assertEqual([m for _, _, m in self.prompts], [cm.OPUS, cm.OPUS, cm.FABLE])
        self.assertEqual(self.prompts[0][1], ("WebSearch", "WebFetch"))
        self.assertEqual(self.prompts[1][1], ("Read", "Grep", "Glob"))
        self.assertAlmostEqual(view["review"]["cost_usd"], 0.4 + 1.25 + 0.5)
        self.assertEqual({k: round(v, 2) for k, v in view["result"]["step_usd"].items()},
                         {"research": 0.4, "review": 1.25, "check": 0.5})
        result = view["result"]
        self.assertTrue(result["checked"])
        items = {i["title"] or i["id"]: i for i in result["items"]}
        self.assertEqual(items["Intro"]["advice"], "Fine, and short.", "the check's fix is applied")
        self.assertEqual(items["Intro"]["check"]["before"], {"advice": "Fine."})
        self.review.start(USER)
        self.jobs.wait_all(30)
        self.assertEqual([s for s, _, _ in self.prompts].count("research"), 1, "research is kept for 30 days")

    def test_replies_are_checked_before_anyone_sees_them(self) -> None:
        view = self._done()
        items = {i["title"] or i["id"]: i for i in view["result"]["items"]}
        self.assertTrue(items["Intro"]["evidence"][0]["found"])
        self.assertFalse(items["Tests"]["evidence"][0]["found"], "a quote not in the file is marked")
        self.assertEqual(items["Old tools"]["evidence"], [], "a source outside the pack is dropped")
        self.assertNotIn("9.9", {i["id"] for i in view["result"]["items"]}, "an unknown piece is dropped")
        self.assertEqual(sum(1 for i in view["result"]["items"] if i["rec"] == "review"), 1,
                         "the piece it skipped is marked, not kept")

    def test_a_failed_check_leaves_the_review_marked_not_checked(self) -> None:
        self.replies.update({"research": Run("[https://x.y]", 0.1, False), "review": self._review_reply()})
        self.review.start(USER)
        self.jobs.wait_all(30)
        result = self.review.latest(USER)["result"]
        self.assertFalse(result["checked"])
        self.assertIn("Not checked", result["check_note"])

    def test_a_review_cut_off_at_its_cap_is_an_error_that_says_what_it_spent(self) -> None:
        self.replies.update({"research": Run("[https://x.y]", 0.1, False), "review": Run("{}", 3.0, True)})
        job = self.review.start(USER)
        self.jobs.wait_all(30)
        self.assertIn("spending cap", self.jobs.get(job["id"]).error)
        self.assertIn("$3.10", self.jobs.get(job["id"]).error)

    def test_the_check_must_be_another_model(self) -> None:
        with self.assertRaises(ApiError):
            self.review.estimate(USER, cm.OPUS, cm.OPUS)

    def test_decisions_apply_together_and_undo_together_byte_for_byte(self) -> None:
        view = self._done()
        rid = view["review"]["id"]
        by_title = {i["title"]: i["id"] for i in view["result"]["items"]}
        for title, choice in (("Tests", "proposal"), ("Old tools", "proposal"), ("Try it first", "proposal")):
            self.review.decide(rid, by_title[title], choice, "")
        claude = self.home / ".claude"
        before = {f: f.read_bytes() for f in (claude / "CLAUDE.md", claude / "rules" / "style.md")}
        self.review.apply(rid)
        text = (claude / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertNotIn("## Testing", text)
        self.assertIn("Use donsetch for plain web pages.", text)
        self.assertIn("## Try your work", (claude / "rules" / "style.md").read_text(encoding="utf-8"))
        with self.assertRaises(ApiError):
            self.review.apply(rid)
        self.review.undo(rid)
        self.assertEqual({f: f.read_bytes() for f in before}, before)

    def test_a_file_edited_since_the_review_is_not_applied(self) -> None:
        view = self._done()
        rid = view["review"]["id"]
        old = next(i["id"] for i in view["result"]["items"] if i["title"] == "Old tools")
        self.review.decide(rid, old, "proposal", "")
        path = self.home / ".claude" / "CLAUDE.md"
        path.write_text(CLAUDE_MD.replace("Intro line.", "Edited by hand."), encoding="utf-8")
        with self.assertRaises(ApiError) as e:
            self.review.apply(rid)
        self.assertIn("changed since the review", str(e.exception))

    def test_a_hand_edit_to_a_file_no_decision_touches_does_not_block_applying(self) -> None:
        view = self._done()
        rid = view["review"]["id"]
        old = next(i["id"] for i in view["result"]["items"] if i["title"] == "Old tools")
        self.review.decide(rid, old, "proposal", "")
        style = self.home / ".claude" / "rules" / "style.md"
        style.write_text(RULE + "\nAdded by hand.\n", encoding="utf-8")
        self.review.apply(rid)
        self.assertIn("donsetch", (self.home / ".claude" / "CLAUDE.md").read_text(encoding="utf-8"))
        self.assertEqual(style.read_text(encoding="utf-8"), RULE + "\nAdded by hand.\n")

    def test_a_review_never_stays_marked_running_without_a_job(self) -> None:
        # The class: a review row left "running" when no job is working on it. Three ways in: a second start
        # refused by the first one's claim, a failure that is not a RunError, and an app restart mid-review.
        gate = threading.Event()
        self.replies.update({"research": Run("[https://x.y]", 0.1, False), "review": self._review_reply(),
                             "check": self._check_reply(self._pieces()["# Global"]["id"])})
        real = self.review.run

        def slow(*args) -> Run:
            gate.wait(10)
            return real(*args)
        self.review.run = slow
        first = self.review.start(USER)
        with self.assertRaises(ApiError):
            self.review.start(USER)
        self.assertEqual(self.review.latest(USER)["review"]["status"], "running", "the refused start left no row")
        gate.set()
        self.jobs.wait_all(30)
        self.assertEqual(self.jobs.get(first["id"]).status, "done")

        def broken(*args) -> Run:
            raise KeyError("boom")
        self.review.run = broken
        self.review.start(USER)
        self.jobs.wait_all(30)
        self.assertEqual(self.review.latest(USER)["review"]["status"], "error", "any failure is recorded")

        self.store.insert("instruction_reviews", {"id": "rv-orphan", "scope": USER, "status": "running",
                                                  "model": cm.OPUS, "check_model": cm.FABLE,
                                                  "at": "2099-01-01T00:00:00+00:00"})
        orphan = self.review.latest(USER)["review"]
        self.assertEqual((orphan["id"], orphan["status"]), ("rv-orphan", "error"))
        self.assertIn("closed", orphan["error"])

    def test_talking_a_piece_through_revises_it_and_keeps_the_old_advice(self) -> None:
        view = self._done()
        rid = view["review"]["id"]
        old = next(i for i in view["result"]["items"] if i["title"] == "Old tools")
        self.replies["talk"] = Run(json.dumps({"rec": "keep", "advice": "Keep it, you still use it.",
                                               "confidence": "High", "reply": "Kept."}), 0.2, False)
        self.review.talk(rid, old["id"], "I still use bifrost at work", cm.SONNET)
        self.jobs.wait_all(30)
        item = next(i for i in self.review.get(rid)["result"]["items"] if i["id"] == old["id"])
        self.assertEqual(item["rec"], "keep")
        self.assertEqual(item["talk"][0]["before"]["rec"], "change")
        self.assertEqual(self.prompts[-1][2], cm.SONNET)


class WiredTest(unittest.TestCase):
    setUp = ReviewTest.setUp
    tearDown = ReviewTest.tearDown
    _run = ReviewTest._run

    def test_the_engine_answers_the_review_requests(self) -> None:
        from skillcheck.service.api import Service
        service = Service(Channel(io.StringIO()), home=self.tmp / "engine", makers=[], claude_home=self.home)
        try:
            handlers = service.handlers()
            for name in ("scopes", "estimate", "start", "latest", "get", "decide", "talk", "preview", "apply",
                         "undo"):
                self.assertIn(f"review.{name}", handlers)
            self.assertEqual(handlers["review.scopes"]({})["scopes"][0]["id"], USER)
            plan = handlers["review.estimate"]({"scope": USER})
            self.assertEqual((plan["model"], plan["check_model"], plan["files"]), (cm.OPUS, cm.FABLE, 2))
            self.assertIsNone(handlers["review.latest"]({"scope": USER})["review"])
        finally:
            service.jobs.wait_all()
            service.store.close()


class CostTest(unittest.TestCase):
    def test_the_estimate_is_not_below_what_the_real_reviews_cost_nor_far_above(self) -> None:
        """Matt's two real reviews of Dec 23, 2026 (Opus 5.5 reviewing, Fable 5.2 checking). An estimate that comes
        in low is what he saw both times, and he decides from it whether to spend the money."""
        for chars, pieces, research, real in ((343_377, 76, True, 5.3848), (368_385, 115, False, 6.4849)):
            total = sum(s["usd"] for s in review_cost.steps("claude-opus-5-5", "claude-fable-5-2", chars, pieces,
                                                            research))
            self.assertGreaterEqual(total, real, f"{pieces} pieces")
            self.assertLessEqual(total, real * 1.15, f"{pieces} pieces")

    def test_the_research_estimate_covers_what_the_real_research_cost(self) -> None:
        step = review_cost.steps("claude-opus-5-5", "claude-fable-5-2", 343_377, 76, True)[0]
        self.assertEqual(step["step"], "research")
        self.assertGreaterEqual(step["usd"], 1.2616)
        self.assertLessEqual(step["usd"], 1.2616 * 1.15)


class ApplyTest(unittest.TestCase):
    def test_keep_discuss_and_no_decision_leave_a_piece_exactly_as_it_was(self) -> None:
        pieces = cut(ReviewFile("CLAUDE.md", "x", CLAUDE_MD, "every session", True), 0)
        items = [{"id": p["id"], "piece": p["id"], "rec": "change", "proposed": "## X\n"} for p in pieces]
        texts = new_texts(pieces, items, {pieces[0]["id"]: "keep", pieces[1]["id"]: "discuss"})
        self.assertEqual(texts["CLAUDE.md"], CLAUDE_MD)

    def test_only_a_plain_success_counts_as_a_finished_run(self) -> None:
        def res(data: dict | None, rc: int = 0, cancelled: bool = False) -> ProcResult:
            return ProcResult(rc, json.dumps(data) if data else "", "boom", 1.0, cancelled=cancelled)
        ok = read_result(res({"type": "result", "subtype": "success", "is_error": False, "result": "{}",
                              "total_cost_usd": 0.42}))
        self.assertEqual((ok.text, ok.cost_usd, ok.cut_off), ("{}", 0.42, False))
        capped = read_result(res({"type": "result", "subtype": "error_max_budget_usd", "is_error": True,
                                  "total_cost_usd": 3.01}))
        self.assertEqual((capped.cut_off, capped.cost_usd, capped.why), (True, 3.01, "it reached its spending cap"))
        safety = read_result(res({"subtype": "success", "is_error": False, "safety_stops": 1, "result": "cut",
                                  "total_cost_usd": 0.1}))
        self.assertTrue(safety.cut_off)
        self.assertIn("safety", safety.why)
        self.assertTrue(read_result(res({"subtype": "error_max_turns", "total_cost_usd": 1})).cut_off)
        for bad in (res(None, rc=1), res({"subtype": "success", "result": ""}),
                    res({"subtype": "success", "result": "x", "total_cost_usd": 0.2}, cancelled=True)):
            with self.assertRaises(RunError):
                read_result(bad)
        with self.assertRaises(RunError) as e:
            read_result(res({"subtype": "success", "result": "x", "total_cost_usd": 0.2}, cancelled=True))
        self.assertEqual(e.exception.cost_usd, 0.2, "a cancelled run still says what it spent")

    def test_a_reply_that_is_not_json_is_refused(self) -> None:
        with self.assertRaises(RunError):
            read_review("I think it is fine", [], set(), Path("."), set())


if __name__ == "__main__":
    unittest.main()
