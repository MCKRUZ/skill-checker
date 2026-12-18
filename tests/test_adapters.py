"""Adapter behaviour that depends on how the outside tool is invoked."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skillcheck.adapters import Context
from skillcheck.adapters import live, quality, security
from skillcheck.models import Skill
from skillcheck.runner import ProcResult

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


if __name__ == "__main__":
    unittest.main()


class Tier3KeyTest(unittest.TestCase):
    """Tier 3 runs Claude Code on test tasks. Without the key in its launch, NVIDIA's tool falls back to whatever
    provider key the machine has (a dead OpenAI one here) and refuses to start."""
    KEYS = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "NVIDIA_API_KEY", "NVIDIA_INFERENCE_KEY", "SKILL_EVAL_LLM_PROVIDER",
            "SKILLCHECK_T3_AGENT", "SKILLEVALUATOR_OUTPUT_PROVENANCE_KEY_FILE")

    def launch(self, ctx: Context, machine: dict) -> dict:
        out_dir = Path(tempfile.mkdtemp())
        launches = []
        ctx.only = {live.SkillEvaluatorT3.id}

        def fake_stream(cmd, **kw):
            if "--version" in cmd:
                return ProcResult(0, "harbor 0.27.0", "", 0.1)
            launches.append(kw.get("env") or {})
            return ProcResult(1, "", "boom", 0.1)

        cls = live.SkillEvaluatorT3
        with mock.patch.object(live, "stream", fake_stream), mock.patch.object(cls, "binary", lambda self: "se"), \
                mock.patch.object(cls, "_harbor_path", staticmethod(lambda: Path("harbor.exe"))), \
                mock.patch.object(live, "_docker", lambda: True), mock.patch.dict("os.environ", {}, clear=False):
            for name in self.KEYS:
                os.environ.pop(name, None)
            os.environ.update(machine)
            self.assertEqual((True, ""), cls().available(ctx))
            self.assertTrue(cls().info(ctx)["env_ok"])
            cls().execute(Skill(name="s", path=str(out_dir), rel="s"), ctx)
            self.assertEqual(machine.get("ANTHROPIC_API_KEY"), os.environ.get("ANTHROPIC_API_KEY"))
        return launches[0]

    def test_tier3_gets_the_anthropic_key_and_uses_anthropic_even_with_another_providers_key_on_the_machine(self):
        ctx = Context(out_dir=Path(tempfile.mkdtemp()), live=True, anthropic_key="sk-test")
        env = self.launch(ctx, {"OPENAI_API_KEY": "dead-openai"})
        self.assertEqual("sk-test", env.get("ANTHROPIC_API_KEY"))
        self.assertEqual("anthropic", env.get("SKILL_EVAL_LLM_PROVIDER"))

    def test_tier3_keeps_a_provider_chosen_on_the_machine(self):
        ctx = Context(out_dir=Path(tempfile.mkdtemp()), live=True, anthropic_key="sk-test")
        env = self.launch(ctx, {"SKILL_EVAL_LLM_PROVIDER": "nv_build", "NVIDIA_API_KEY": "nv"})
        self.assertEqual("nv_build", env.get("SKILL_EVAL_LLM_PROVIDER"))
        self.assertEqual("sk-test", env.get("ANTHROPIC_API_KEY"))

    def test_tier3_without_any_anthropic_key_says_so_before_it_runs(self):
        ctx = Context(out_dir=Path(tempfile.mkdtemp()), live=True, only={live.SkillEvaluatorT3.id})
        cls = live.SkillEvaluatorT3
        with mock.patch.object(cls, "binary", lambda self: "se"), mock.patch.object(live, "_docker", lambda: True), \
                mock.patch.dict("os.environ", {}, clear=False):
            for name in self.KEYS:
                os.environ.pop(name, None)
            os.environ["OPENAI_API_KEY"] = "dead-openai"
            ok, why = cls().available(ctx)
        self.assertFalse(ok)
        self.assertIn("Anthropic", why)

    def test_tier3_keeps_its_signing_key_in_skillchecks_own_folder(self):
        # Its default home is AppData, which Windows redirects for programs started from a packaged app (the
        # Claude desktop app); SkillEvaluator then refuses the folder and every run fails before it starts.
        home = Path(tempfile.mkdtemp())
        ctx = Context(out_dir=Path(tempfile.mkdtemp()), live=True, anthropic_key="sk-test")
        env = self.launch(ctx, {"SKILLCHECK_HOME": str(home)})
        self.assertEqual(str(home / "skillevaluator" / "output-provenance.key"),
                         env.get("SKILLEVALUATOR_OUTPUT_PROVENANCE_KEY_FILE"))

    def test_tier3_leaves_a_signing_key_location_set_on_the_machine_alone(self):
        ctx = Context(out_dir=Path(tempfile.mkdtemp()), live=True, anthropic_key="sk-test")
        env = self.launch(ctx, {"SKILLEVALUATOR_OUTPUT_PROVENANCE_KEY_FILE": "D:/keys/se.key"})
        self.assertNotIn("SKILLEVALUATOR_OUTPUT_PROVENANCE_KEY_FILE", env)


class Tier3GuardTest(unittest.TestCase):
    """On 2026-12-18 a Tier 3 run started harbor.exe, Avast held it in its sandbox, and the machine had to be reset.
    Docker checkers must never start on their own, must be stopped when they go silent, and must be held to small
    load limits; and harbor must prove it can start before the real run."""

    def setUp(self):
        self.ctx = Context(out_dir=Path(tempfile.mkdtemp()), live=True, anthropic_key="sk-test",
                           only={live.SkillEvaluatorT3.id})
        self.skill = Skill(name="s", path=tempfile.mkdtemp(), rel="s")
        self.calls: list[tuple[list, dict]] = []

    def execute(self, probe: ProcResult, main: ProcResult | None = None):
        def fake_stream(cmd, **kw):
            self.calls.append((list(cmd), kw))
            return probe if "--version" in cmd else (main or ProcResult(1, "", "boom", 0.1))

        cls = live.SkillEvaluatorT3
        with mock.patch.object(live, "stream", fake_stream), mock.patch.object(cls, "binary", lambda self: "se"), \
                mock.patch.object(cls, "_harbor_path", staticmethod(lambda: Path("C:/tools/se/Scripts/harbor.exe"))), \
                mock.patch.object(live, "_docker", lambda: True):
            return cls().execute(self.skill, self.ctx)

    def test_docker_checkers_never_start_as_part_of_an_ordinary_check(self):
        # An ordinary check, the re-check after Improve and the continuous workflow all leave `only` empty.
        ctx = Context(out_dir=Path(tempfile.mkdtemp()), live=True, anthropic_key="sk-test")
        for cls in (live.SkillEvaluatorT3, live.SkillScanTest):
            with mock.patch.object(cls, "binary", lambda self: "x"), mock.patch.object(live, "_docker", lambda: True):
                ok, why = cls().available(ctx)
            self.assertFalse(ok, cls.id)
            self.assertIn("only when you start it", why)

    def test_docker_checkers_run_when_started_by_name(self):
        for cls in (live.SkillEvaluatorT3, live.SkillScanTest):
            ctx = Context(out_dir=Path(tempfile.mkdtemp()), live=True, anthropic_key="sk-test", only={cls.id})
            with mock.patch.object(cls, "binary", lambda self: "x"), mock.patch.object(live, "_docker", lambda: True):
                self.assertEqual((True, ""), cls().available(ctx), cls.id)

    def test_starting_by_name_does_not_get_round_live_checks_being_off(self):
        ctx = Context(out_dir=Path(tempfile.mkdtemp()), live=False, only={live.SkillEvaluatorT3.id})
        with mock.patch.object(live.SkillEvaluatorT3, "binary", lambda self: "x"):
            ok, why = live.SkillEvaluatorT3().available(ctx)
        self.assertFalse(ok)
        self.assertIn("Live evaluation is off", why)

    def test_every_run_is_held_to_one_agent_at_a_time_and_small_limits(self):
        self.execute(ProcResult(0, "harbor 0.27.0", "", 0.1))
        cmd = self.calls[-1][0]

        def value(flag):
            return cmd[cmd.index(flag) + 1]
        self.assertEqual("1", value("--n-concurrent"))
        self.assertEqual("2", value("--override-cpus"))
        self.assertEqual("4096", value("--override-memory-mb"))
        self.assertEqual("1500000", value("--max-agent-tokens"))
        self.assertEqual("3", value("--max-cases"))

    def test_the_run_is_stopped_when_silent_and_by_the_cancel_button(self):
        self.execute(ProcResult(0, "harbor 0.27.0", "", 0.1))
        kw = self.calls[-1][1]
        self.assertEqual(15 * 60, kw.get("stall_timeout"))
        self.assertIs(self.ctx.cancel, kw.get("cancel"))

    def test_harbor_that_will_not_start_skips_tier3_and_names_the_file_for_an_exception(self):
        stuck = ProcResult(-1, "", "no output for 60s", 60.0, stalled=True)
        r = self.execute(stuck)
        self.assertEqual("skipped", r.status)
        self.assertIn("Avast", r.reason)
        self.assertIn(str(Path("C:/tools/se/Scripts/harbor.exe")), r.reason)
        self.assertEqual(1, len(self.calls), "the real Tier 3 run must not start")

    def test_the_start_up_check_runs_the_harbor_file_itself_not_its_python(self):
        self.execute(ProcResult(0, "harbor 0.27.0", "", 0.1))
        cmd, kw = self.calls[0]
        self.assertEqual([str(Path("C:/tools/se/Scripts/harbor.exe")), "--version"], cmd)
        self.assertFalse(kw.get("direct", True))
        self.assertTrue(kw.get("stall_timeout"))

    def test_a_stalled_run_says_what_happened(self):
        r = self.execute(ProcResult(0, "harbor 0.27.0", "", 0.1),
                         ProcResult(-1, "", "no output for 900s", 900.0, stalled=True))
        self.assertEqual("error", r.status)
        self.assertIn("No progress for 15 minutes", r.reason)

    def test_harbor_is_looked_for_beside_skillevaluators_python(self):
        scripts = Path(tempfile.mkdtemp())
        (scripts / "python.exe").write_text("")
        (scripts / "harbor.exe").write_text("")
        with mock.patch.object(live, "tool_python", lambda name: str(scripts / "python.exe") if name == "skillevaluator"
                               else None):
            self.assertEqual(scripts / "harbor.exe", live.SkillEvaluatorT3._harbor_path())

    def test_the_skillscan_sandbox_test_is_also_stopped_when_silent_and_by_the_cancel_button(self):
        calls = []

        def fake_stream(cmd, **kw):
            calls.append(kw)
            return ProcResult(-1, "", "no output for 900s", 900.0, stalled=True)

        ctx = Context(out_dir=Path(tempfile.mkdtemp()), live=True, only={live.SkillScanTest.id})
        cls = live.SkillScanTest
        with mock.patch.object(live, "stream", fake_stream), mock.patch.object(cls, "binary", lambda self: "x"), \
                mock.patch.object(live, "_docker", lambda: True):
            r = cls().execute(self.skill, ctx)
        self.assertEqual(15 * 60, calls[0].get("stall_timeout"))
        self.assertIs(ctx.cancel, calls[0].get("cancel"))
        self.assertIn("No progress for 15 minutes", r.reason)
