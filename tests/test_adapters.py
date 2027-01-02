"""Adapter behaviour that depends on how the outside tool is invoked."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skillcheck import skill_settings
from skillcheck.adapters import ALL_ADAPTERS, Context
from skillcheck.adapters import live, quality, security
from skillcheck.models import Skill
from skillcheck.runner import ProcResult
from skillcheck.service.toolsetup import INSTALLERS

SPECTOR_REPORT = {
    "risk_assessment": {"score": 20, "recommendation": "SAFE", "severity": "low"},
    "issues": [{"id": "R1", "pattern": "Shell execution", "category": "code_execution", "severity": "high",
                "location": {"file": "scripts/a.py", "start_line": 3}, "finding": "os.system"}],
    "analysis_completeness": {"coverage_percent": 100, "is_complete": True},
}


class SkillSpectorTest(unittest.TestCase):
    def test_report_is_read_from_stdout_because_file_output_is_unsupported_on_windows(self):
        # SkillSpector refuses --output on Windows ("Safe file output is unsupported on this platform").
        # The adapter must take the report from stdout and save it itself.
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            return ProcResult(0, json.dumps(SPECTOR_REPORT), "", 0.1)

        out_dir = Path(tempfile.mkdtemp())
        skill = Skill(name="s", path=str(out_dir), rel="s")
        adapter = security.SkillSpector()
        with mock.patch.object(security, "run", fake_run), \
                mock.patch.object(security.SkillSpector, "binary", lambda self: "skillspector"):
            r = adapter.run(skill, Context(out_dir=out_dir))

        self.assertNotIn("--output", calls[0])
        self.assertEqual(r.status, "ok")
        self.assertEqual(len(r.findings), 1)
        self.assertEqual(r.score, 80.0)
        self.assertTrue(Path(r.raw_file).is_file())
        self.assertEqual(json.loads(Path(r.raw_file).read_text(encoding="utf-8")), SPECTOR_REPORT)


class SkillScanAuditTest(unittest.TestCase):
    def test_each_rule_family_lands_in_its_security_category_whatever_its_wording(self):
        # "Attempts to inject new system-level instructions" matched no injection keyword and was filed as
        # "content", so a prompt-injection warning never counted toward the verdict.
        rules = {"PROMPT_009: Attempts to inject new system-level instructions": "prompt_injection",
                 "CRED_002: Reads a stored token": "credential_access",
                 "EXFIL_001: Sends data to a remote host": "exfiltration",
                 "SSRF_001: Reaches the cloud metadata address": "network",
                 "SUPPLY_003: Installs an unpinned package": "supply_chain",
                 "UNI_001: Hidden characters in text": "obfuscation"}
        report = {"findings": [{"severity": "high", "message": m, "evidence": "Additional rules:"} for m in rules],
                  "risk_score": 2, "passed": True}
        out_dir = Path(tempfile.mkdtemp())
        skill = Skill(name="s", path=str(out_dir), rel="s")
        with mock.patch.object(security, "run", lambda cmd, **kw: ProcResult(0, json.dumps(report), "", 0.1)), \
                mock.patch.object(security.SkillScan, "binary", lambda self: "skillscan"):
            r = security.SkillScan().run(skill, Context(out_dir=out_dir))
        self.assertEqual(list(rules.values()), [f.category for f in r.findings])


KEY_401 = "HTTP 401 (code=invalid_api_key, type=invalid_request_error)"


class CheckerAiFailureTest(unittest.TestCase):
    """A checker whose AI part could not run (a rejected key, no provider) says so on its run. That is never a
    finding about the skill: it must not raise a warning, change the verdict, or reach the improver."""

    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "SKILL.md").write_text("---\nname: s\ndescription: d\n---\n", encoding="utf-8")
        self.skill = Skill(name="s", path=str(self.dir), rel="s")

    def evaluator(self) -> object:
        groups = [
            {"category": "RUBRIC_EVAL", "severity": "high", "check_name": "llm_unavailable",
             "message": f"LLM judge unavailable; rubric evaluation did not run: {KEY_401}: Check the credentials.",
             "suggestion": "Configure a public LLM provider", "occurrences": [{"file_path": "", "line_number": None}]},
            {"category": "QUALITY", "severity": "medium", "check_name": "missing_examples",
             "message": "Missing recommended section: '## Examples'", "occurrences": [{}]},
        ]

        def fake_run(cmd, **kwargs):
            out = Path(cmd[cmd.index("-o") + 1])
            (out / "x_tier1.json").write_text(json.dumps({"finding_groups": groups, "overall_status": "failed",
                                                          "quality_summary": [{"overall_score": 90}]}),
                                              encoding="utf-8")
            return ProcResult(1, "", "", 0.1)

        with mock.patch.object(quality, "run", fake_run), \
                mock.patch.object(quality.SkillEvaluatorT1, "binary", lambda self: "skillevaluator"):
            return quality.SkillEvaluatorT1().run(self.skill, Context(out_dir=self.dir))

    def predictor(self, message: str) -> object:
        report = {"findings": [{"severity": "info", "message": message, "analyzer": "predict"}],
                  "risk_score": 0, "passed": True}
        with mock.patch.object(security, "run", lambda cmd, **kw: ProcResult(0, json.dumps(report), "", 0.1)), \
                mock.patch.object(security.SkillScanPredict, "binary", lambda self: "skillscan"):
            return security.SkillScanPredict().run(self.skill, Context(out_dir=self.dir))

    def test_a_checker_whose_ai_could_not_run_says_so_and_files_no_finding(self):
        t1 = self.evaluator()
        self.assertEqual("ok", t1.status)   # its other checks did run
        self.assertEqual(["Missing recommended section: '## Examples'"], [f.title for f in t1.findings])
        self.assertIn("401", t1.reason)
        failed = self.predictor(f"Prediction failed for scenario 'Process a document': Client error '401 "
                                f"Unauthorized' for url 'https://api.openai.com/v1/chat/completions'")
        none = self.predictor("No LLM provider available for prediction")
        for run, word in ((failed, "401"), (none, "No LLM provider")):
            self.assertEqual("error", run.status)
            self.assertEqual([], run.findings)
            self.assertIsNone(run.score)
            self.assertIn(word, run.reason)

    def test_an_audit_whose_ai_review_failed_keeps_its_rules_and_says_so(self):
        # It was filed as a hidden note, so "pass, 100" looked like a full review when only the rules had run.
        report = {"findings": [{"severity": "INFO", "analyzer": "llm",
                                "message": "LLM analysis failed: Extra data: line 2 column 1"},
                               {"severity": "low", "message": "UNI_001: Odd spacing"}],
                  "risk_score": 0, "passed": True}
        with mock.patch.object(security, "run", lambda cmd, **kw: ProcResult(0, json.dumps(report), "", 0.1)), \
                mock.patch.object(security.SkillScan, "binary", lambda self: "skillscan"):
            run = security.SkillScan().run(self.skill, Context(out_dir=self.dir))
        self.assertEqual(("ok", "pass"), (run.status, run.verdict))
        self.assertEqual(["Odd spacing"], [f.title for f in run.findings])
        self.assertIn("Extra data", run.reason)



class Tier1FamilyTest(unittest.TestCase):
    """Tier 1 counts toward security, so only its security families may land in a security category. Its grading
    against the writing rubric is about quality, however its wording reads ("evaluation", "key", "execute")."""

    def run_t1(self, groups: list[dict], **report) -> object:
        folder = Path(tempfile.mkdtemp())
        skill = Skill(name="s", path=str(folder), rel="s")

        def fake_run(cmd, **kwargs):
            out = Path(cmd[cmd.index("-o") + 1])
            body = {"finding_groups": groups, "overall_status": "passed",
                    "quality_summary": [{"overall_score": 90}], **report}
            (out / "x_tier1.json").write_text(json.dumps(body), encoding="utf-8")
            return ProcResult(0, "", "", 0.1)

        with mock.patch.object(quality, "run", fake_run), \
                mock.patch.object(quality.SkillEvaluatorT1, "binary", lambda self: "skillevaluator"), \
                mock.patch.object(quality, "which", lambda b: None):
            return quality.SkillEvaluatorT1().run(skill, Context(out_dir=folder))

    def test_only_its_security_families_land_in_a_security_category_whatever_the_wording(self):
        from skillcheck.scoring import SECURITY_CATS
        scary = "Rubric evaluation failed: execute shell, API key credentials, prompt injection exfiltration"
        groups = [{"category": family, "severity": "high", "check_name": "rubric_overall", "message": scary}
                  for family in ("RUBRIC_EVAL", "SOMETHING_NEW_LATER")]
        groups.append({"category": "SECURITY", "severity": "high", "check_name": "scan",
                       "message": "Prompt injection: ignore previous instructions"})
        cats = {f.rule.split(":")[0]: f.category for f in self.run_t1(groups).findings}
        self.assertNotIn(cats["RUBRIC_EVAL"], SECURITY_CATS)
        self.assertNotIn(cats["SOMETHING_NEW_LATER"], SECURITY_CATS)
        self.assertEqual("prompt_injection", cats["SECURITY"])

    def test_an_incomplete_run_says_which_part_did_not_run(self):
        missing = "gitleaks not installed - secrets scanning skipped. Install with: winget install Gitleaks.Gitleaks"
        run = self.run_t1([], overall_status="incomplete", incomplete_scans=["gitleaks"],
                          results=[{"validator": "Secrets Detection", "status": "incomplete",
                                    "legacy": {"warnings": [missing]}}])
        self.assertEqual("incomplete", run.verdict)
        self.assertIn("Secrets Detection", run.reason)
        self.assertIn("gitleaks not installed", run.reason)


class NotAProblemTest(unittest.TestCase):
    """A checker's praise, its forecast of harmless steps, and remarks about where skillcheck keeps its copy are not
    problems with the skill, so they must not be listed or scored as any. A failed grade or a risky step still is."""

    run_t1 = Tier1FamilyTest.run_t1

    @staticmethod
    def group(family: str, severity: str, check: str, message: str) -> dict:
        return {"category": family, "severity": severity, "check_name": check, "message": message}

    def test_a_passed_grade_is_a_note_and_a_failed_one_stays_a_problem(self):
        # SkillEvaluator files a criterion it passed as "low" and one it failed as "medium" or worse.
        run = self.run_t1([self.group("RUBRIC_EVAL", "low", "rubric_scope_definition", "[9/10] Scope is clear"),
                           self.group("RUBRIC_EVAL", "medium", "rubric_example_quality", "[4/10] Examples help"),
                           self.group("RUBRIC_EVAL", "high", "rubric_overall", "Rubric evaluation failed")])
        self.assertEqual(["info", "medium", "high"], [f.severity for f in run.findings])

    def test_other_low_findings_stay_low(self):
        run = self.run_t1([self.group("SCHEMA", "low", "description_trigger", "Description has no 'Use when'")])
        self.assertEqual(["low"], [f.severity for f in run.findings])

    def test_a_personal_folder_path_is_a_privacy_note_but_other_personal_details_stay_serious(self):
        from skillcheck.scoring import SECURITY_CATS
        run = self.run_t1([self.group("PII", "high", "personal_paths", "Personal Windows user path: C:\\Users\\sam"),
                           self.group("PII", "high", "ssn", "Looks like a social security number"),
                           self.group("GITLEAKS", "high", "personal_paths", "A key in a file")])
        path, ssn, key = run.findings
        self.assertEqual(("low", "privacy"), (path.severity, path.category))
        self.assertNotIn("privacy", SECURITY_CATS)
        self.assertEqual([("high", "secrets")] * 2, [(f.severity, f.category) for f in (ssn, key)])

    def test_where_the_copy_is_kept_is_not_reported(self):
        run = self.run_t1([self.group("SCHEMA", "medium", "folder_hierarchy",
                                      "Skill not in standard location (skills/ or team-skills/)")])
        self.assertEqual([], run.findings)

    def test_a_missing_author_is_reported_once(self):
        schema = self.group("SCHEMA", "low", "author_missing", "Author not specified in metadata")
        spec = self.group("QUALITY", "medium", "quality_correctness",
                          "SKILL_SPEC recommended field missing: 'metadata.author'")
        for groups in ([schema, spec], [spec, schema]):
            self.assertEqual([spec["message"]], [f.title for f in self.run_t1(groups).findings])
        self.assertEqual([schema["message"]], [f.title for f in self.run_t1([schema]).findings])

    def test_a_harmless_predicted_step_is_a_note_and_a_risky_one_stays_a_problem(self):
        folder = Path(tempfile.mkdtemp())
        levels = ["low", "medium", "high", "critical"]
        report = {"findings": [{"severity": s, "message": f"[Predicted] step {s}"} for s in levels],
                  "risk_score": 1, "passed": True}
        with mock.patch.object(security, "run", lambda cmd, **kw: ProcResult(0, json.dumps(report), "", 0.1)), \
                mock.patch.object(security.SkillScanPredict, "binary", lambda self: "skillscan"):
            run = security.SkillScanPredict().run(Skill(name="s", path=str(folder), rel="s"), Context(out_dir=folder))
        self.assertEqual(["info", "medium", "high", "critical"], [f.severity for f in run.findings])


class SkillScanAiReviewTest(unittest.TestCase):
    """SkillScan's AI review raised different small worries on every run of one unchanged skill (2026-12-18), so its
    medium and low remarks are notes. Its serious ones, and everything its fixed rules find, still count."""

    def audit(self, *findings: tuple[str, str, str], risk: float = 0, passed: bool = True) -> object:
        report = {"findings": [{"analyzer": who, "source": who, "severity": sev, "message": msg}
                               for who, sev, msg in findings],
                  "risk_score": risk, "threshold": 6.0, "passed": passed}
        folder = Path(tempfile.mkdtemp())
        with mock.patch.object(security, "run", lambda cmd, **kw: ProcResult(0, json.dumps(report), "", 0.1)), \
                mock.patch.object(security.SkillScan, "binary", lambda self: "skillscan"):
            return security.SkillScan().run(Skill(name="s", path=str(folder), rel="s"), Context(out_dir=folder))

    def test_only_the_ai_reviews_small_worries_become_notes(self):
        levels = ("CRITICAL", "HIGH", "MEDIUM", "LOW")
        ai = self.audit(*[("llm", s, "A worry") for s in levels])
        self.assertEqual(["critical", "high", "info", "info"], [f.severity for f in ai.findings])
        rules = self.audit(*[("static", s, "UNI_001: Odd spacing") for s in levels])
        self.assertEqual(["critical", "high", "medium", "low"], [f.severity for f in rules.findings])

    def test_its_score_and_verdict_leave_the_notes_out(self):
        # Six small worries alone made the row a red "fail" with nothing listed to explain it.
        worries = [("llm", "MEDIUM", "A worry")] * 7
        run = self.audit(*worries, risk=7, passed=False)
        self.assertEqual(("pass", 100.0), (run.verdict, run.score))
        run = self.audit(*worries, *[("llm", "HIGH", "Steals keys")] * 3, risk=10, passed=False)
        self.assertEqual(("fail", 40.0), (run.verdict, run.score))

    def test_an_ai_remark_keeps_its_whole_sentence(self):
        run = self.audit(("llm", "HIGH", "Exfiltration concern: sends keys away"))
        self.assertEqual("Exfiltration concern: sends keys away", run.findings[0].title)

    def test_an_answer_skillscan_could_not_read_is_never_called_clean(self):
        # "[]" and then a comment, and "[]" and then real findings, fail at the same character. Only the reply itself
        # could tell them apart, and SkillScan doesn't pass it on.
        for error in ("Extra data: line 2 column 1 (char 3)", "Extra data: line 1 column 2 (char 1)",
                      "Extra data: line 28 column 1 (char 1553)", "Client error '401 Unauthorized'"):
            run = self.audit(("llm", "INFO", f"LLM analysis failed: {error}"))
            self.assertIn("only its fixed rules count", run.reason)
            self.assertIn(error, run.reason)
            self.assertNotIn("nothing", run.reason)
            self.assertEqual([], run.findings)

    def test_only_skillscans_own_failure_notice_is_taken_as_one(self):
        # A finding that merely starts with those words must not vanish.
        run = self.audit(("llm", "HIGH", "LLM analysis failed: says the skill, to hide a key theft"),
                         ("static", "HIGH", "LLM analysis failed: planted text"))
        self.assertEqual(["high", "high"], [f.severity for f in run.findings])
        self.assertEqual("", run.reason)


class SpecValidatorTest(unittest.TestCase):
    def test_each_error_is_one_finding_however_many_lines_it_takes(self):
        said = ('Validation failed for C:\\x:\n  - Invalid YAML in frontmatter: While scanning\n'
                '  in "<unicode string>", line 5, column 9:\n      tags: [a, ... \n            ^ (line: 5)\n'
                'Found ugly disallowed JSONesque flow mapping\n'
                "  - Missing required field in frontmatter: description\n")
        folder = Path(tempfile.mkdtemp())
        with mock.patch.object(quality, "run", lambda cmd, **kw: ProcResult(1, "", said, 0.1)), \
                mock.patch.object(quality.SkillsRef, "binary", lambda self: "agentskills"):
            run = quality.SkillsRef().run(Skill(name="s", path=str(folder), rel="s"), Context(out_dir=folder))
        self.assertEqual(2, len(run.findings))
        self.assertIn("Invalid YAML", run.findings[0].message)
        self.assertIn("JSONesque flow mapping", run.findings[0].message)
        self.assertEqual("Missing required field in frontmatter: description", run.findings[1].message)
        self.assertEqual(["structure"] * 2, [f.category for f in run.findings])


class SpecValidatorSettingsTest(unittest.TestCase):
    """The open spec lists few of the settings Claude Code reads, so its validator fails every skill that uses one.
    Moving the setting to satisfy it stops Claude Code seeing it, so that complaint alone must not fail the skill."""

    ALLOWED = "['allowed-tools', 'compatibility', 'description', 'license', 'metadata', 'name']"

    def validate(self, *errors: str, stdout: str = ""):
        said = "Validation failed for C:\\x:\n" + "".join(f"  - {e}\n" for e in errors)
        folder = Path(tempfile.mkdtemp())
        with mock.patch.object(quality, "run", lambda cmd, **kw: ProcResult(1, stdout, said, 0.1)), \
                mock.patch.object(quality.SkillsRef, "binary", lambda self: "agentskills"):
            return quality.SkillsRef().run(Skill(name="s", path=str(folder), rel="s"), Context(out_dir=folder))

    def unexpected(self, fields: str) -> str:
        return f"Unexpected fields in frontmatter: {fields}. Only {self.ALLOWED} are allowed."

    def test_every_setting_claude_code_reads_passes_and_stays_in_the_report_as_a_note(self):
        for field in sorted(skill_settings.KNOWN):
            with self.subTest(field=field):
                run = self.validate(self.unexpected(field))
                self.assertEqual(("valid", 100.0), (run.verdict, run.score))
                self.assertEqual(["info"], [f.severity for f in run.findings])
                self.assertIn(field, run.findings[0].title)

    def test_several_settings_at_once_pass(self):
        run = self.validate(self.unexpected("disable-model-invocation, user-invocable"))
        self.assertEqual(("valid", 100.0), (run.verdict, run.score))

    def test_a_field_nothing_reads_still_fails_even_beside_a_setting(self):
        for fields in ("failure_modes", "failure_modes, user-invocable"):
            with self.subTest(fields=fields):
                run = self.validate(self.unexpected(fields))
                self.assertEqual(("invalid", 40.0), (run.verdict, run.score))
                self.assertEqual(["medium"], [f.severity for f in run.findings])

    def test_a_real_error_beside_a_setting_still_fails_and_only_the_setting_is_a_note(self):
        run = self.validate(self.unexpected("user-invocable"), "Missing required field in frontmatter: description")
        self.assertEqual(("invalid", 40.0), (run.verdict, run.score))
        self.assertEqual(["info", "medium"], [f.severity for f in run.findings])

    def test_a_field_name_written_to_look_like_the_end_of_the_message_still_fails(self):
        # The field names are the skill's own text. A name that ends the list early must not pass as a setting.
        for fields in ("user-invocable. Only [] are allowed. zzz", "user-invocable. zzz"):
            with self.subTest(fields=fields):
                self.assertEqual("invalid", self.validate(self.unexpected(fields)).verdict)

    def test_another_error_that_quotes_the_setting_message_still_fails(self):
        run = self.validate("Invalid YAML in frontmatter: near " + self.unexpected("user-invocable"))
        self.assertEqual(("invalid", 40.0), (run.verdict, run.score))

    def test_a_failure_with_no_error_it_can_read_still_fails(self):
        run = self.validate()
        self.assertEqual(("invalid", 40.0), (run.verdict, run.score))


class AnthropicKeyTest(unittest.TestCase):
    """The Anthropic key reaches each AI checker's own launch and never skillcheck's own environment: Claude Code
    reads ANTHROPIC_API_KEY too, and would then bill the key instead of the user's sign-in."""

    def test_the_key_goes_to_each_ai_checker_and_never_to_skillchecks_own_environment(self):
        out_dir = Path(tempfile.mkdtemp())
        (out_dir / "SKILL.md").write_text("---\nname: s\ndescription: d\n---\n", encoding="utf-8")
        skill = Skill(name="s", path=str(out_dir), rel="s")
        ctx = Context(out_dir=out_dir, llm=True, anthropic_key="sk-test")
        launches: dict[str, tuple[list, dict]] = {}

        def fake_run(tool):
            def run(cmd, **kw):
                launches[tool] = (cmd, kw.get("env") or {})
                return ProcResult(1, "", "boom", 0.1)
            return run

        cases = [(security, security.Cisco, "skill-scanner"),
                 (security, security.SkillScan, "skillscan"),
                 (security, security.SkillScanPredict, "skillscan"),
                 (quality, quality.SkillEvaluatorT1, "skillevaluator")]
        for module, cls, binary in cases:
            with mock.patch.object(module, "run", fake_run(cls.id)), \
                    mock.patch.object(cls, "binary", lambda self, b=binary: b), \
                    mock.patch.dict("os.environ", {}, clear=False):
                os.environ.pop("ANTHROPIC_API_KEY", None)
                os.environ.pop("SKILL_SCANNER_LLM_API_KEY", None)
                cls().run(skill, ctx)
                self.assertNotIn("ANTHROPIC_API_KEY", os.environ)
        self.assertEqual("sk-test", launches["cisco"][1].get("SKILL_SCANNER_LLM_API_KEY"))
        for tool in ("skillscan", "skillscan-predict", "skillevaluator-t1"):
            with self.subTest(tool=tool):
                self.assertEqual("sk-test", launches[tool][1].get("ANTHROPIC_API_KEY"))
        self.assertIn("claude", launches["skillscan"][0])
        self.assertIn("claude", launches["skillscan-predict"][0])
        # With the dead OpenAI key also set machine-wide, SkillEvaluator refuses to choose unless told which.
        self.assertEqual("anthropic", launches["skillevaluator-t1"][1].get("SKILL_EVAL_LLM_PROVIDER"))

    def test_tier2_embeds_through_openrouter_and_its_keys_stay_out_of_skillchecks_own_environment(self):
        out_dir = Path(tempfile.mkdtemp())
        skill = Skill(name="s", path=str(out_dir), rel="s")
        ctx = Context(out_dir=out_dir, llm=True, anthropic_key="sk-test", openrouter_key="or-test")
        launches = []

        def fake_run(cmd, **kw):
            launches.append(kw.get("env") or {})
            return ProcResult(1, "", "boom", 0.1)

        cls = quality.SkillEvaluatorT2
        with mock.patch.object(quality, "run", fake_run), mock.patch.object(cls, "binary", lambda self: "se"), \
                mock.patch.dict("os.environ", {}, clear=False):
            for name in ("NVIDIA_API_KEY", "OPENAI_API_KEY", "SKILL_EVAL_EMBEDDING_PROVIDER",
                         "SKILL_EVAL_LLM_PROVIDER", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY"):
                os.environ.pop(name, None)
            self.assertEqual((True, ""), cls().available(ctx))
            self.assertTrue(cls().info(ctx)["env_ok"])
            cls().execute(skill, ctx)
            self.assertNotIn("OPENROUTER_API_KEY", os.environ)
            self.assertNotIn("SKILL_EVAL_EMBEDDING_API_KEY", os.environ)
            self.assertNotIn("ANTHROPIC_API_KEY", os.environ)
        env = launches[0]
        self.assertEqual("openai-compatible", env.get("SKILL_EVAL_EMBEDDING_PROVIDER"))
        self.assertEqual("or-test", env.get("SKILL_EVAL_EMBEDDING_API_KEY"))
        self.assertEqual("https://openrouter.ai/api/v1", env.get("SKILL_EVAL_EMBEDDING_BASE_URL"))
        self.assertEqual("openai/text-embedding-3-small", env.get("SKILL_EVAL_EMBEDDING_MODEL"))
        # Tier 2 refuses to start without a chat provider set, though this check only embeds.
        self.assertEqual("anthropic", env.get("SKILL_EVAL_LLM_PROVIDER"))
        self.assertEqual("sk-test", env.get("ANTHROPIC_API_KEY"))

    def test_tier2_with_openrouter_but_no_anthropic_key_says_what_is_missing(self):
        ctx = Context(out_dir=Path(tempfile.mkdtemp()), llm=True, openrouter_key="or-test")
        cls = quality.SkillEvaluatorT2
        with mock.patch.object(cls, "binary", lambda self: "se"), mock.patch.dict("os.environ", {}, clear=False):
            for name in ("NVIDIA_API_KEY", "OPENAI_API_KEY", "SKILL_EVAL_EMBEDDING_PROVIDER",
                         "SKILL_EVAL_LLM_PROVIDER"):
                os.environ.pop(name, None)
            ok, why = cls().available(ctx)
        self.assertFalse(ok)
        self.assertIn("Anthropic", why)

    def test_a_missing_vault_entry_reads_as_no_key(self):
        from skillcheck.ai_keys import read_vault
        self.assertEqual("", read_vault("DevSecret:skillcheck-test-entry-that-does-not-exist"))


class InstallerTest(unittest.TestCase):
    def test_the_app_only_installs_checkers_skillcheck_has(self):
        # A checker taken out of skillcheck must leave the installer too, or it installs something nothing runs.
        self.assertEqual(set(), set(INSTALLERS) - {cls.id for cls in ALL_ADAPTERS})


if __name__ == "__main__":
    unittest.main()
