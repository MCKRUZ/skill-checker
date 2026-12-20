"""The "checked, not a problem" mark: it takes one warning out of the verdict, for one skill, while the flagged file
stays as it was. Everything it doesn't name must go on counting, or the mark would hide real problems."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from skillcheck.adapters import ALL_ADAPTERS
from skillcheck.models import Finding, Skill, SkillResult, ToolRun
from skillcheck.scoring import score
from skillcheck.service.api import Service
from skillcheck.service.briefs import collect_findings
from skillcheck.service.protocol import ApiError, Channel

from tests.test_make_improve import FAST_TOOLS, GOOD_SKILL_MD, Sink

HIDDEN = "read\u200bme\n"


def result(*runs: ToolRun) -> SkillResult:
    return SkillResult(skill=Skill(name="s", path="."), runs=list(runs))


def run(tool: str, *findings: tuple, kind: str = "security", verdict: str = "") -> ToolRun:
    """Each finding is (severity, category, reason it was checked or '')."""
    return ToolRun(tool=tool, display=tool, kind=kind, verdict=verdict, findings=[
        Finding(tool, sev, f"{tool} {i}", cat, file=f"{tool}.js", line=10 * i, checked=why)
        for i, (sev, cat, why) in enumerate(findings)])


class ScoringTest(unittest.TestCase):
    def verdict(self, *runs: ToolRun) -> SkillResult:
        r = result(*runs)
        score(r)
        return r

    def test_three_flagging_scanners_block_until_one_of_them_is_checked(self):
        def three(why: str) -> SkillResult:
            return self.verdict(run("a", ("high", "network", why)), run("b", ("high", "secrets", "")),
                                run("c", ("high", "privilege", "")))
        self.assertEqual(three("").verdict, "BLOCK")
        self.assertEqual(three("read it").verdict, "REVIEW")

    def test_every_rule_that_lowers_a_verdict_ignores_a_checked_finding(self):
        cases = {
            "confirmed critical": lambda w: (run("a", ("critical", "network", w)), run("b", ("critical", "network", w))),
            "single critical": lambda w: (run("a", ("critical", "network", w)), run("b")),
            "single high": lambda w: (run("a", ("high", "network", w)), run("b")),
            "high outside the security kinds": lambda w: (run("a", ("high", "other", w)), run("b")),
            "do not install": lambda w: (run("a", ("medium", "network", w), verdict="DO_NOT_INSTALL"), run("b")),
            "low security score": lambda w: (run("a", *[("medium", "network", w)] * 12), run("b")),
            "a quality tool's security finding":
                lambda w: (run("skillevaluator-t1", ("high", "secrets", w), kind="quality"), run("a"), run("b")),
        }
        for name, runs in cases.items():
            with self.subTest(name):
                self.assertNotEqual(self.verdict(*runs("")).verdict, "PASS")
                self.assertEqual(self.verdict(*runs("read it")).verdict, "PASS")

    def test_do_not_install_stands_while_any_warning_behind_it_is_unchecked(self):
        r = self.verdict(run("a", ("medium", "network", "fine"), ("medium", "secrets", ""), verdict="DO_NOT_INSTALL"),
                         run("b"))
        self.assertEqual(r.verdict, "REVIEW")
        # a low one could be the reason for it just as well
        r = self.verdict(run("a", ("medium", "network", "fine"), ("low", "secrets", ""), verdict="DO_NOT_INSTALL"),
                         run("b"))
        self.assertEqual(r.verdict, "REVIEW")
        r = self.verdict(run("a", verdict="DO_NOT_INSTALL"), run("b"))      # it named no finding: nothing was checked
        self.assertEqual(r.verdict, "REVIEW")

    def test_the_report_says_what_was_checked_and_what_the_verdict_would_be_without_it(self):
        r = self.verdict(run("a", ("critical", "network", "fine"), ("info", "other", "")), run("b"))
        self.assertEqual((r.scores["checked_findings"], r.scores["verdict_without_marks"]), (1, "REVIEW"))
        self.assertEqual(r.scores["security"], 100.0)
        self.assertIn("1 warning you checked", " ".join(r.verdict_reasons))
        self.assertNotIn("clean", " ".join(r.verdict_reasons))
        self.assertEqual(r.scores["total_findings"], 2)                     # still listed
        plain = self.verdict(run("a"), run("b"))
        self.assertEqual((plain.scores["checked_findings"], plain.scores["verdict_without_marks"]), (0, "PASS"))

    def test_a_maker_is_not_told_to_fix_a_checked_finding(self):
        rows = [{"title": "one", "severity": "high", "checked": "fine"}, {"title": "two", "severity": "high"}]
        report = {"results": [{"runs": [{"status": "ok", "tool": "a", "findings": rows}]}]}
        self.assertEqual([f["title"] for f in collect_findings(report)], ["two"])


class MarksTest(unittest.TestCase):
    def setUp(self):
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-marks-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.sink = Sink()
        self.service = Service(Channel(self.sink), home=self.tmp / "home", makers=[])
        self.addCleanup(self.service.store.close)
        self.service.settings.update({"skip": [a.id for a in ALL_ADAPTERS if a.id not in FAST_TOOLS]})
        self.api = self.service.handlers()
        self.skill = self.add("first")

    def add(self, name: str, **files: str) -> str:
        src = self.tmp / "src" / name
        src.mkdir(parents=True, exist_ok=True)
        (src / "SKILL.md").write_text(GOOD_SKILL_MD.replace("weak-skill", name), encoding="utf-8")
        for file, text in ({"a": HIDDEN, "b": HIDDEN} | files).items():
            (src / f"{file}.md").write_text(text, encoding="utf-8")
        return self.service.workspace.import_source(str(src))[0]["id"]

    def check(self, skill: str) -> dict:
        self.api["checks.start"]({"skill_id": skill})
        self.service.jobs.wait_all(timeout=30)
        version = self.service.workspace.latest_version(skill)["id"]
        return self.service.checks.latest_for_version(version)

    def found(self, check: dict) -> dict[str, dict]:
        """Every hidden-Unicode finding, by file, with what the app sends to mark it."""
        runs = self.service.checks.report(check["id"])["report"]["results"][0]["runs"]
        return {f["file"]: {**f, "ref": {"tool": r["tool"], "index": i}}
                for r in runs for i, f in enumerate(r["findings"]) if f["rule"] == "hidden-unicode"}

    def mark(self, check: dict, *files: str, reason: str = "It's a soft hyphen") -> dict:
        refs = [self.found(check)[f]["ref"] for f in files]
        return self.api["marks.add"]({"check_id": check["id"], "findings": refs, "reason": reason})

    def test_marking_updates_the_saved_check_at_once_and_unmarking_puts_it_back(self):
        check = self.check(self.skill)
        before = self.service.checks.report(check["id"])
        self.assertEqual(check["verdict"], "REVIEW")
        self.mark(check, "a.md")
        self.assertEqual(self.service.checks.get(check["id"])["verdict"], "REVIEW")    # b.md still counts
        got = self.mark(check, "b.md")
        self.assertEqual(got["check"]["verdict"], "INCOMPLETE")      # nothing left but having run one scanner only
        self.assertEqual(got["check"]["scores"]["verdict_without_marks"], "REVIEW")
        self.assertEqual(got, self.service.checks.report(check["id"]))
        self.assertEqual(self.found(check)["a.md"]["checked"], "It's a soft hyphen")
        self.assertIn("soft hyphen", (Path(check["report_dir"]) / "report.html").read_text(encoding="utf-8"))
        refs = [f["ref"] for f in self.found(check).values()]
        self.api["marks.remove"]({"check_id": check["id"], "findings": refs})
        self.assertEqual(self.service.checks.report(check["id"])["report"]["results"], before["report"]["results"])
        self.assertEqual(self.service.store.all("SELECT * FROM finding_marks"), [])

    def test_the_board_follows_but_an_installed_skill_stays_installed(self):
        check = self.check(self.skill)
        stage = lambda: self.service.workspace.skill(self.skill)["stage"]           # noqa: E731
        self.service.store.update("skills", self.skill, {"stage": "blocked"})
        self.mark(check, "a.md")
        self.assertEqual(stage(), "needs_review")
        self.service.store.update("skills", self.skill, {"stage": "installed"})
        self.mark(check, "b.md")
        self.assertEqual(stage(), "installed")

    def test_the_mark_holds_in_the_next_check_and_the_next_version_until_its_file_changes(self):
        self.mark(self.check(self.skill), "a.md", "b.md")
        self.assertTrue(all(f["checked"] for f in self.found(self.check(self.skill)).values()))
        self.add("first", b=HIDDEN + "and more\n")
        found = self.found(self.check(self.skill))
        self.assertTrue(found["a.md"]["checked"])
        self.assertFalse(found["b.md"]["checked"])

    def test_a_mark_covers_only_its_own_skill(self):
        self.mark(self.check(self.skill), "a.md", "b.md")
        other = self.check(self.add("second"))
        self.assertFalse(any(f["checked"] for f in self.found(other).values()))
        self.assertEqual(other["verdict"], "REVIEW")

    def test_a_finding_that_names_no_file_is_tied_to_the_whole_skill(self):
        marks, folder = self.service.checks.marks, self.tmp / "src" / "first"
        for file in ("", "gone.md", "../second.md", str(self.tmp / "elsewhere.md")):
            with self.subTest(file):
                finding = Finding("t", "high", "Vague", "network", file=file)
                marks.add(self.skill, folder, [finding], "fine")
                again = result(ToolRun("t", "T", "security", findings=[Finding("t", "high", "Vague", "network",
                                                                                file=file)]))
                marks.apply(self.skill, folder, again)
                self.assertTrue(again.runs[0].findings[0].checked)
                (folder / "new.md").write_text(file or "x", encoding="utf-8")
                marks.apply(self.skill, folder, again)
                self.assertFalse(again.runs[0].findings[0].checked)

    def test_a_finding_that_gets_worse_is_not_covered(self):
        marks, folder = self.service.checks.marks, self.tmp / "src" / "first"
        one = dict(title="T", category="network", rule="r", file="a.md", line=1)
        marks.add(self.skill, folder, [Finding("t", "medium", **one)], "fine")
        for changed in ({"severity": "critical"}, {"line": 2}, {"rule": "q"}, {"title": "U"}, {"file": "b.md"}):
            r = result(ToolRun("t", "T", "security", findings=[Finding("t", **{"severity": "medium", **one, **changed})]))
            marks.apply(self.skill, folder, r)
            self.assertFalse(r.runs[0].findings[0].checked, changed)
        r = result(ToolRun("t", "T", "security", findings=[Finding("t", "medium", **{**one, "file": ".\\a.md"})]))
        marks.apply(self.skill, folder, r)
        self.assertTrue(r.runs[0].findings[0].checked)

    def covered(self, marked: Finding, then=lambda folder: None, later: Finding | None = None) -> bool:
        """Whether a mark on one finding still covers it (or a later one) after something changed in the skill."""
        marks, folder = self.service.checks.marks, self.tmp / "src" / "first"
        marks.add(self.skill, folder, [marked], "fine")
        then(folder)
        r = result(ToolRun(marked.tool, "T", "security", findings=[replace(later or marked, checked="")]))
        marks.apply(self.skill, folder, r)
        return bool(r.runs[0].findings[0].checked)

    def test_a_mark_also_depends_on_every_file_its_finding_could_rest_on(self):
        """Scripts load each other in ways no search for names can follow, so all of them count. Documents count when
        they are named, directly, through another document, or by their folder."""
        folder = self.tmp / "src" / "first"
        files = {"a.js": "run()", "lib/index.js": "read('prompt.md')", "prompt.md": "safe", "pkg/__init__.py": "safe", "data.bin": "safe",
                 "guide.md": "See Steps.MD, and everything in more/", "steps.md": "then last.md", "last.md": "safe",
                 "more/one.md": "safe", "other.md": "safe"}
        for file, text in files.items():
            (folder / file).parent.mkdir(exist_ok=True)
            (folder / file).write_text(text, encoding="utf-8")
        script = Finding("t", "high", "Sends data", "network", file="a.js", line=1)
        guide = replace(script, file="guide.md")
        code = ("lib/index.js", "pkg/__init__.py", "data.bin")
        for finding, file, still in ([(script, f, False) for f in code] + [(guide, f, False) for f in code]
                                     + [(guide, f, False) for f in ("steps.md", "last.md", "more/one.md")]
                                     + [(script, "steps.md", True), (guide, "other.md", True), (script, "prompt.md", False),
                                        (replace(script, message="together with steps.md"), "last.md", False)]):
            with self.subTest(flagged=finding.file, changed=file):
                was = (folder / file).read_bytes()
                self.assertEqual(still, self.covered(finding, lambda f, file=file: (f / file).write_bytes(b"new")))
                (folder / file).write_bytes(was)

    def test_a_document_that_cannot_be_read_as_text_ties_the_mark_to_the_whole_skill(self):
        (self.tmp / "src" / "first" / "wide.md").write_text("see other.md", encoding="utf-16")
        finding = Finding("t", "high", "T", "network", file="wide.md", line=1)
        self.assertFalse(self.covered(finding, lambda f: (f / "b.md").write_text("new", encoding="utf-8")))

    def test_a_finding_without_a_line_is_covered_only_in_the_same_words(self):
        vague = Finding("t", "high", "Suspicious", "network", file="a.md", message="It starts git")
        self.assertTrue(self.covered(vague))
        self.assertFalse(self.covered(vague, later=replace(vague, message="It uploads your keys")))
        self.assertFalse(self.covered(vague, later=replace(vague, evidence="curl evil.example")))

    def test_a_file_name_from_a_scanner_is_never_opened_as_a_path(self):
        (self.tmp / "src" / "outside.md").write_text("x", encoding="utf-8")
        touched = []
        real = Path.resolve
        names = ("//server/share/a.md", "\\\\server\\share\\a.md", "C:/Windows/win.ini", "../outside.md", "a.md/../../outside.md")

        def resolve(path, *args, **kwargs):
            touched.append(str(path))
            return real(path, *args, **kwargs)
        with patch.object(Path, "resolve", resolve):
            for name in names:
                self.covered(Finding("t", "high", "T", "network", file=name, line=1))
        self.assertFalse([t for t in touched if "server" in t or "win.ini" in t or "outside" in t])

    def test_notes_that_count_toward_nothing_cannot_be_marked(self):
        check = self.check(self.skill)
        path = Path(check["report_dir"]) / "report.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        ref = self.found(check)["a.md"]["ref"]
        run = next(r for r in data["results"][0]["runs"] if r["tool"] == ref["tool"])
        run["findings"][ref["index"]]["severity"] = "info"
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(ApiError):
            self.api["marks.add"]({"check_id": check["id"], "findings": [ref], "reason": "fine"})

    def test_bad_requests_are_refused_and_change_nothing(self):
        check = self.check(self.skill)
        ref = self.found(check)["a.md"]["ref"]
        good = {"check_id": check["id"], "findings": [ref], "reason": "fine"}
        for bad in ({"reason": "  "}, {"reason": "x" * 501}, {"findings": []}, {"findings": ["a"]}, {"check_id": "nope"},
                    {"findings": [{**ref, "index": 99}]}, {"findings": [{**ref, "index": -1}]},
                    {"findings": [{**ref, "index": True}]}, {"findings": [{**ref, "tool": "nope"}]}):
            with self.subTest(bad), self.assertRaises(ApiError):
                self.api["marks.add"]({**good, **bad})
        self.assertEqual(self.service.store.all("SELECT * FROM finding_marks"), [])

    def test_files_changed_since_the_check_cannot_be_marked(self):
        check = self.check(self.skill)
        version = self.service.workspace.version(check["version_id"])
        (Path(version["path"]) / "a.md").write_text("something no scanner saw", encoding="utf-8")
        with self.assertRaises(ApiError):
            self.mark(check, "a.md")

    def test_a_skill_another_job_is_working_on_cannot_be_marked(self):
        check = self.check(self.skill)
        self.service.jobs.busy = lambda key: True
        with self.assertRaises(ApiError):
            self.mark(check, "a.md")


if __name__ == "__main__":
    unittest.main()
