"""Core tests that need no external scanners:  python -m unittest discover -s tests"""
import json
import tempfile
import unittest
from pathlib import Path

from skillcheck.adapters.base import Context
from skillcheck.adapters.builtin import BuiltinHygiene, BuiltinStructure
from skillcheck.compare import compare
from skillcheck.models import Finding, SkillResult, ToolRun, categorize, to_dict
from skillcheck.report.html import write_html
from skillcheck.scoring import score
from skillcheck.targets import parse_frontmatter, parse_github, resolve

EX = Path(__file__).resolve().parent.parent / "examples"


def run_with(tool, kind, *findings):
    return ToolRun(tool=tool, display=tool, kind=kind, findings=list(findings))


class TargetTests(unittest.TestCase):
    def test_frontmatter_folded(self):
        fm, body = parse_frontmatter("---\nname: x\ndescription: >-\n  one\n  two\n---\nbody")
        self.assertEqual(fm["description"], "one two")
        self.assertEqual(body, "body")

    def test_github_parsing(self):
        g = parse_github("https://github.com/anthropics/skills/tree/main/skills/pdf")
        self.assertEqual((g["owner"], g["repo"], g["ref"], g["sub"]), ("anthropics", "skills", "main", "skills/pdf"))
        self.assertEqual(parse_github("anthropics/skills")["sub"], "")

    def test_discover_library(self):
        _, skills, _ = resolve(str(EX / "library"))
        self.assertEqual(sorted(s.name for s in skills), ["commit-helper", "good-skill", "shady-formatter"])


class ScoringTests(unittest.TestCase):
    def setUp(self):
        _, skills, _ = resolve(str(EX / "library" / "good-skill"))
        self.skill = skills[0]

    def test_confirmed_critical_blocks(self):
        res = SkillResult(self.skill, [
            run_with("a", "security", Finding("a", "critical", "inj", "prompt_injection", file="SKILL.md", line=8)),
            run_with("b", "security", Finding("b", "high", "inj", "prompt_injection", file="SKILL.md", line=9)),
            run_with("c", "security")])
        score(res)
        self.assertEqual(res.verdict, "BLOCK")
        self.assertEqual(res.scores["clusters"][0]["confirmations"], 2)

    def test_single_scanner_critical_only_reviews(self):
        res = SkillResult(self.skill, [
            run_with("a", "security", Finding("a", "critical", "eval", "code_execution", file="SKILL.md")),
            run_with("b", "security"), run_with("c", "security")])
        score(res)
        self.assertEqual(res.verdict, "REVIEW")

    def test_a_scanner_with_a_high_finding_is_never_called_clean_whatever_its_category(self):
        for category in ("content", "discoverability", "license", "other", "prompt_injection"):
            res = SkillResult(self.skill, [
                run_with("a", "security", Finding("a", "high", "Designed to steal code", category, file="SKILL.md")),
                run_with("b", "security"), run_with("c", "security")])
            score(res)
            self.assertEqual("REVIEW", res.verdict, category)
            self.assertNotIn("clean", " ".join(res.verdict_reasons), category)

    def test_clean_passes_and_too_few_is_incomplete(self):
        res = SkillResult(self.skill, [run_with("a", "security"), run_with("b", "security")])
        score(res)
        self.assertEqual(res.verdict, "PASS")
        res = SkillResult(self.skill, [run_with("a", "security")])
        score(res)
        self.assertEqual(res.verdict, "INCOMPLETE")

    def test_categorize(self):
        self.assertEqual(categorize("YARA_prompt_injection_generic"), "prompt_injection")
        self.assertEqual(categorize("sg02-os-system-with-download", "curl | sh"), "remote_payload")


class BuiltinTests(unittest.TestCase):
    def test_structure_and_hygiene(self):
        _, skills, _ = resolve(str(EX / "library"))
        by = {s.name: s for s in skills}
        ctx = Context(out_dir=Path(tempfile.mkdtemp()))
        good = BuiltinStructure().execute(by["good-skill"], ctx)
        shady = BuiltinStructure().execute(by["shady-formatter"], ctx)
        self.assertGreater(good.score, shady.score)
        self.assertTrue(any("trigger" in f.title for f in shady.findings))
        self.assertEqual(BuiltinHygiene().execute(by["good-skill"], ctx).status, "ok")


class CompareTests(unittest.TestCase):
    def test_conflict_and_merge(self):
        skills = [resolve(str(EX / "compare" / n))[1][0] for n in ("mine", "theirs", "merged")]
        c = compare(skills)
        self.assertEqual(len(c["conflicts"]), 1)          # 50 vs 72 characters
        self.assertGreaterEqual(len(c["shared"]), 2)
        self.assertIsNotNone(c["merge_coverage"])


class ReportTests(unittest.TestCase):
    def test_untrusted_text_cannot_break_out(self):
        _, skills, _ = resolve(str(EX / "library" / "good-skill"))
        evil = "</script><script>alert(1)</script><!--"
        res = SkillResult(skills[0], [run_with("a", "security", Finding("a", "high", evil, "other", evidence=evil))])
        score(res)
        data = {"mode": "single", "target": evil, "generated_at": "now", "results": [to_dict(res)], "library": {},
                "compare": {}, "environment": {}, "tools": []}
        out = Path(tempfile.mkdtemp()) / "r.html"
        html = write_html(json.loads(json.dumps(data, default=str)), out).read_text(encoding="utf-8")
        self.assertNotIn("</script><script>alert(1)", html)


if __name__ == "__main__":
    unittest.main()
