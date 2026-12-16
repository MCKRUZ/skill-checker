"""What Claude Code's /insights wrote, read where it left it and never changed or copied."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from skillcheck.runner import remove_tree
from skillcheck.service.api import Service
from skillcheck.service.insights import Insights
from skillcheck.service.protocol import ApiError, Channel


def facet(session: str, outcome: object = "fully_achieved", **extra) -> dict:
    return {"session_id": session, "outcome": outcome, "underlying_goal": "Fix the build",
            "brief_summary": "Fixed it.", "claude_helpfulness": "very_helpful", "session_type": "single_task",
            "primary_success": "good_debugging", "friction_detail": "", "friction_counts": {},
            "user_satisfaction_counts": {"likely_satisfied": 1}, "goal_categories": {"bug_fix": 1}, **extra}


class InsightsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-insights-"))
        self.addCleanup(remove_tree, self.tmp)
        self.folder = self.tmp / "usage-data"
        (self.folder / "facets").mkdir(parents=True)
        self.costs: dict[str, dict] = {}
        self.insights = Insights(self.folder, lambda ids: {s: self.costs[s] for s in ids if s in self.costs})

    def report(self, name: str, text: str = "<html><body>report</body></html>") -> Path:
        path = self.folder / name
        path.write_text(text, encoding="utf-8")
        return path

    def judged(self, *facets: dict) -> None:
        for f in facets:
            (self.folder / "facets" / f"{f['session_id']}.json").write_text(json.dumps(f), encoding="utf-8")

    def test_reports_are_the_dated_files_newest_first_and_the_undated_copy_is_left_out(self) -> None:
        self.report("report-2026-12-01-090000.html")
        self.report("report-2026-12-16-114315.html")
        self.report("report.html")
        self.report("report-2026-12-16-114315.html.bak")
        found = self.insights.reports()
        self.assertEqual([r["file"] for r in found["reports"]],
                         ["report-2026-12-16-114315.html", "report-2026-12-01-090000.html"])
        self.assertEqual(found["reports"][0]["at"], "2026-12-16T11:43:15")
        self.assertEqual(found["reports"][0]["path"], str(self.folder / "report-2026-12-16-114315.html"))

    def test_no_folder_means_no_reports_rather_than_an_error(self) -> None:
        empty = Insights(self.tmp / "missing", lambda _ids: {})
        self.assertEqual(empty.reports()["reports"], [])
        self.assertEqual(empty.outcomes()["judged"], 0)

    def test_a_report_is_read_whole_and_unchanged(self) -> None:
        text = "<html><script>copy()</script><p>café</p></html>"
        self.report("report-2026-12-16-114315.html", text)
        found = self.insights.report("report-2026-12-16-114315.html")
        self.assertEqual(found["html"], text)
        self.assertEqual(found["at"], "2026-12-16T11:43:15")

    def test_only_a_dated_report_in_the_folder_itself_can_be_read(self) -> None:
        (self.tmp / "secret.html").write_text("no", encoding="utf-8")
        self.report("report.html")
        for name in ("../secret.html", "report.html", "facets/x.json", "..\\secret.html",
                     "report-2026-12-16-114315.html/../../secret.html", "report-2026-12-16-999999.html"):
            with self.assertRaises(ApiError, msg=name):
                self.insights.report(name)

    def test_judged_sessions_keep_known_fields_and_name_the_files_that_could_not_be_read(self) -> None:
        self.judged(facet("s1", first_prompt="what I typed", extra_field="x"))
        (self.folder / "facets" / "broken.json").write_text("{not json", encoding="utf-8")
        (self.folder / "facets" / "list.json").write_text("[1, 2]", encoding="utf-8")
        found = self.insights.sessions()
        self.assertEqual(sorted(found["unreadable"]), ["broken.json", "list.json"])
        s1 = found["judged"]["s1"]
        self.assertEqual(s1["outcome"], "fully_achieved")
        self.assertEqual(s1["summary"], "Fixed it.")
        self.assertNotIn("first_prompt", s1)
        self.assertNotIn("extra_field", s1)
        self.assertNotIn("what I typed", json.dumps(found))

    def test_wrongly_typed_fields_are_dropped_not_trusted(self) -> None:
        self.judged(facet("s1", outcome=5, friction_counts={"buggy_code": "many", "wrong_approach": 2},
                          brief_summary=["x"]))
        s1 = self.insights.judged("s1")
        assert s1 is not None
        self.assertEqual(s1["outcome"], "")
        self.assertEqual(s1["summary"], "")
        self.assertEqual(s1["friction"], {"wrong_approach": 2})

    def test_one_session_is_judged_or_none(self) -> None:
        self.judged(facet("s1", outcome="not_achieved"))
        self.assertEqual((self.insights.judged("s1") or {})["outcome"], "not_achieved")
        self.assertIsNone(self.insights.judged("s2"))

    def test_outcomes_count_what_worked_and_what_the_sessions_that_did_not_cost(self) -> None:
        self.judged(facet("s1"), facet("s2", "mostly_achieved"), facet("s3", "partially_achieved",
                    friction_counts={"buggy_code": 2}), facet("s4", "not_achieved",
                    friction_counts={"buggy_code": 1, "wrong_approach": 1}), facet("s5", "not_achieved"))
        self.costs = {"s1": {"cost": 1.0, "tokens": 10}, "s2": {"cost": 2.0, "tokens": 20},
                      "s3": {"cost": 4.0, "tokens": 40}, "s4": {"cost": 8.0, "tokens": 80}}
        found = self.insights.outcomes()
        self.assertEqual((found["judged"], found["worked"], found["costed"]), (5, 2, 4))
        self.assertAlmostEqual(found["missed_cost"], 12.0)
        groups = {g["outcome"]: g for g in found["groups"]}
        self.assertEqual([g["outcome"] for g in found["groups"]],
                         ["fully_achieved", "mostly_achieved", "partially_achieved", "not_achieved"])
        self.assertEqual((groups["not_achieved"]["sessions"], groups["not_achieved"]["costed"]), (2, 1))
        self.assertAlmostEqual(groups["not_achieved"]["cost"], 8.0)
        self.assertEqual(found["friction"][0], {"kind": "buggy_code", "sessions": 2})

    def test_an_outcome_not_in_the_known_list_still_counts_in_its_own_group(self) -> None:
        self.judged(facet("s1", "abandoned"))
        found = self.insights.outcomes()
        self.assertEqual([g["outcome"] for g in found["groups"]], ["abandoned"])
        self.assertEqual(found["worked"], 0)


class Sink:
    def write(self, text: str) -> None:
        pass

    def flush(self) -> None:
        pass


class Job:
    def step(self, text: str, **_extra) -> None:
        pass

    def cancelled(self) -> bool:
        return False


class InsightsThroughTheAppTest(unittest.TestCase):
    def test_a_session_shows_its_judgement_and_outcomes_carry_its_cost(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="skillcheck-insights-app-"))
        self.addCleanup(remove_tree, tmp)
        service = Service(Channel(Sink()), home=tmp / "home", makers=[], claude_home=tmp)
        self.addCleanup(service.store.close)
        log = tmp / ".claude" / "projects" / "C--work" / "s1.jsonl"
        log.parent.mkdir(parents=True)
        log.write_text(json.dumps({
            "type": "assistant", "timestamp": "2026-12-15T10:00:00.000Z", "cwd": "C:\\work", "sessionId": "s1",
            "requestId": "r1", "uuid": "u1", "message": {"id": "m1", "model": "claude-opus-5-5", "role": "assistant",
                                                        "usage": {"input_tokens": 0, "output_tokens": 1_000_000},
                                                        "content": [{"type": "text", "text": "x"}]}}) + "\n",
            encoding="utf-8")
        facets = tmp / ".claude" / "usage-data" / "facets"
        facets.mkdir(parents=True)
        (facets / "s1.json").write_text(json.dumps(facet("s1", "not_achieved")), encoding="utf-8")
        service.tokens.scan(Job())
        call = service.handlers()
        self.assertEqual(call["tokens.session"]({"session": "s1"})["judged"]["outcome"], "not_achieved")
        self.assertEqual([(s["session"], s["outcome"]) for s in call["tokens.sessions"]({"days": 0})["sessions"]],
                         [("s1", "not_achieved")])
        found = call["insights.outcomes"]({})
        self.assertEqual((found["judged"], found["worked"], found["costed"]), (1, 0, 1))
        self.assertAlmostEqual(found["missed_cost"], 20.0)
        self.assertEqual(call["insights.reports"]({})["reports"], [])


if __name__ == "__main__":
    unittest.main()
