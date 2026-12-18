"""Live evaluations: they run an agent, so they are opt-in (--live / --llm), cost tokens and need Docker or a model.

* SkillEvaluator Tier 3  - paired with-skill / without-skill runs in Docker, reports Skill Lift
* SkillScan test         - runs the skill with Claude in a Docker sandbox and watches its behaviour
* Trigger routing test   - skillcheck's own isolated check of whether the right skill gets picked
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import urllib.request
from pathlib import Path

from ..models import Finding, Skill, ToolRun
from ..claude_cli import locked_args
from ..runner import docker_available, load_json, remove_tree, short_err, stream, which
from .base import Adapter, Context
from .lift_tests import TestsNotWritten, has_tests, write_tests
from .quality import anthropic_provider_env, skillevaluator_launch
from .security import generic_findings

_docker_ok: bool | None = None

# Tier 3 runs Claude Code agents in Docker through NVIDIA's harbor, so every run is small, watched, and stopped when it
# goes quiet. Starting harbor.exe froze the machine twice on 2026-12-18 (Avast's sandbox scan got stuck on it), even for
# `--version`: never start it. launch_guard makes SkillEvaluator run harbor through its python instead.
T3_STALL_MINUTES = 15
T3_CASES = "10"             # SkillEvaluator's own minimum for an adequate answer; each runs with and without the skill
T3_LIMITS = (("--n-concurrent", "SKILLCHECK_T3_CONCURRENT", "1"), ("--override-cpus", "SKILLCHECK_T3_CPUS", "2"),
             ("--override-memory-mb", "SKILLCHECK_T3_MEMORY_MB", "4096"),
             ("--max-agent-tokens", "SKILLCHECK_T3_MAX_TOKENS", "3000000"))


def _docker() -> bool:
    global _docker_ok
    if _docker_ok is None:
        _docker_ok = docker_available()
    return _docker_ok


def _t3_result(results: Path, agent: str) -> tuple[Path | None, dict, dict]:
    """(file, whole result, this agent's part) of the result.json SkillEvaluator writes for the run. Its trials have
    files of the same name, so the one that lists the agent is the right one."""
    for path in results.rglob("result.json"):
        data = load_json(path)
        agents = data.get("agents") if isinstance(data, dict) else None
        if isinstance(agents, dict) and isinstance(agents.get(agent), dict):
            return path, data, agents[agent]
    return None, {}, {}


def _t3_not_a_verdict(data: dict, part: dict) -> str:
    """Why a finished run says nothing about the skill, or "" when it does."""
    if str((data.get("dataset_provenance") or {}).get("mode", "")).startswith("template"):
        return ("SkillEvaluator could not write a test for this skill and used its generic one, "
                "so this result says nothing about the skill")
    if data.get("partial") or part.get("execution_status") != "succeeded":
        return "Only part of the run worked: " + (_t3_errors(data, part) or "some test runs did not finish")
    measured = _t3_measured(part)
    if measured.get("precision") not in ("low", "adequate"):
        n = measured.get("n_cases") or 0
        return f"Only {n} test{'' if n == 1 else 's'} ran, too few for SkillEvaluator to measure a difference"
    return ""


def _t3_measured(part: dict) -> dict:
    """How many tests the lift rests on, and whether SkillEvaluator calls that enough ("precision")."""
    return (part.get("lift_uncertainty") or {}).get("effectiveness") or {}


def _t3_errors(data: dict, part: dict) -> str:
    limit = (data.get("budget") or {}).get("exhausted_limit")
    notes = [f"it reached its {str(limit).replace('_', ' ')} limit"] if limit else []
    return "; ".join(notes + [str(e) for e in (part.get("execution_errors") or [])[:2]])[:300]


class SkillEvaluatorT3(Adapter):
    id = "skillevaluator-t3"
    display = "SkillEvaluator Tier 3 (Skill Lift)"
    kind = "live"
    homepage = "https://docs.nvidia.com/skills/skillevaluator/"
    install = 'uv tool install --python 3.13 "skillevaluator[tier3]"'
    bins = ("skillevaluator",)
    opt_in = "live"
    explicit_start = True
    env_any = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "NVIDIA_INFERENCE_KEY", "NVIDIA_API_KEY")
    description = "Runs an agent on 10 test tasks with and without the skill in Docker; reports Skill Lift."

    def env_ok(self, ctx: Context | None) -> bool:
        return bool(ctx and ctx.anthropic_key) or super().env_ok(ctx)

    @staticmethod
    def _key_file_env() -> dict:
        """Tier 3 signs its outputs with a key it keeps in AppData by default. Windows redirects AppData for a
        program started from a packaged app such as the Claude desktop app, and Tier 3 refuses a redirected folder,
        so the key lives in skillcheck's own folder unless the machine names a place for it."""
        if os.environ.get("SKILLEVALUATOR_OUTPUT_PROVENANCE_KEY_FILE"):
            return {}
        home = Path(os.environ.get("SKILLCHECK_HOME") or Path.home() / ".skillcheck").expanduser()
        return {"SKILLEVALUATOR_OUTPUT_PROVENANCE_KEY_FILE": str(home / "skillevaluator" / "output-provenance.key")}

    @staticmethod
    def _agent() -> str:
        return os.environ.get("SKILLCHECK_T3_AGENT", "claude-code")

    @staticmethod
    def _cases() -> int:
        return int(os.environ.get("SKILLCHECK_T3_CASES", T3_CASES))

    def available(self, ctx: Context) -> tuple[bool, str]:
        ok, why = super().available(ctx)
        if ok and self._agent() == "claude-code" and not (ctx.anthropic_key or os.environ.get("ANTHROPIC_API_KEY")):
            return False, "Needs an Anthropic key: Claude Code does the test tasks"
        if ok and not _docker():
            return False, "Docker is not running"
        return ok, why

    def run(self, skill: Skill, ctx: Context) -> ToolRun:
        work = Path(tempfile.mkdtemp(prefix="se-t3-"))
        try:
            # The tests go inside the skill, so SkillEvaluator gets a copy under the same name.
            copy = work / "skill" / Path(skill.path).resolve().name
            shutil.copytree(skill.path, copy, symlinks=True)
            (work / "results").mkdir()
            if not has_tests(copy):
                write_tests(copy, skill, ctx.anthropic_key or os.environ.get("ANTHROPIC_API_KEY", ""), self._cases())
            return self._evaluate(skill, ctx, str(copy), work / "results")
        except TestsNotWritten as e:
            r = self.new_run()
            r.status, r.reason = "error", f"No agent was started, because the tests could not be written: {e}"
            return r
        finally:
            remove_tree(work)

    def _evaluate(self, skill: Skill, ctx: Context, target: str, results: Path) -> ToolRun:
        r = self.new_run()
        agent = self._agent()
        cmd = [self.binary(), "tier3", "evaluate", target, "--autopilot", "--agents", agent,
               "--env-mode", "docker", "--n-attempts", os.environ.get("SKILLCHECK_T3_ATTEMPTS", "1"),
               "--max-cases", str(self._cases()), "--results-dir", str(results),
               "--progress", "plain"]
        for flag, var, default in T3_LIMITS:
            cmd += [flag, os.environ.get(var, default)]
        launch = skillevaluator_launch(target)
        launch = {**launch, "env": {**launch["env"], **anthropic_provider_env(ctx), **self._key_file_env()}}
        stall = int(os.environ.get("SKILLCHECK_T3_STALL", T3_STALL_MINUTES))
        res = stream(cmd, timeout=int(os.environ.get("SKILLCHECK_T3_TIMEOUT", "7200")), cancel=ctx.cancel,
                     stall_timeout=60 * stall, **launch)
        if res.stalled:
            r.status, r.reason = "error", f"No progress for {stall} minutes, so it was stopped."
            return r
        if "not installed" in (res.stderr + res.stdout).lower() and "tier3" in (res.stderr + res.stdout).lower():
            r.status, r.reason = "skipped", 'Tier 3 extras missing: uv tool install --python 3.13 "skillevaluator[tier3]"'
            return r
        path, data, part = _t3_result(results, agent)
        if path:
            out = ctx.raw_path(skill, self.id)
            shutil.copy(path, out)
            r.raw_file = str(out)
        overall = (part.get("lift") or {}).get("overall") or {}
        if not isinstance(overall.get("delta"), (int, float)):
            r.status = "error"
            r.reason = _t3_errors(data, part) or short_err(res) or "Tier 3 finished without an overall Skill Lift"
            return r
        lift_pts = round(overall["delta"] * 100, 1)                         # fraction -> points
        r.metrics = {"with_skill": overall.get("with_skill"), "without_skill": overall.get("without_skill"),
                     "agent": agent, "model": part.get("model"),
                     "cases": _t3_measured(part).get("n_cases")}
        r.reason = _t3_not_a_verdict(data, part)
        if r.reason:
            r.verdict = "incomplete"
            return r
        r.metrics["skill_lift_points"] = lift_pts
        r.score = max(0.0, min(100.0, 50 + lift_pts))                       # 0 lift -> 50, +50 -> 100
        r.verdict = "helps" if lift_pts > 5 else "hurts" if lift_pts < -2 else "no clear effect"
        if lift_pts < -2:
            r.findings.append(Finding(self.id, "high", "Skill makes the agent worse", "content", rule="negative-lift",
                                      message=f"Skill Lift {lift_pts:+.1f} points versus no skill."))
        elif lift_pts <= 5:
            r.findings.append(Finding(self.id, "low", "No measurable benefit", "content", rule="flat-lift",
                                      message=f"Skill Lift {lift_pts:+.1f} points; the model may not need it."))
        return r


class SkillScanTest(Adapter):
    id = "skillscan-test"
    display = "SkillScan sandbox test"
    kind = "live"
    homepage = "https://pypi.org/project/skillscan/"
    install = "uv tool install skillscan"
    bins = ("skillscan",)
    opt_in = "live"
    explicit_start = True
    description = "Runs the skill with Claude inside a Docker sandbox and reports what it actually tried to do."

    def available(self, ctx: Context) -> tuple[bool, str]:
        ok, why = super().available(ctx)
        if ok and not _docker():
            return False, "Docker is not running"
        return ok, why

    def run(self, skill: Skill, ctx: Context) -> ToolRun:
        r = self.new_run()
        res = stream([self.binary(), "test", str(Path(skill.path) / "SKILL.md"), "--agent", "claude", "--format",
                      "json", "--no-color"], timeout=1800, cancel=ctx.cancel, stall_timeout=60 * T3_STALL_MINUTES)
        if res.stalled:
            r.status, r.reason = "error", f"No progress for {T3_STALL_MINUTES} minutes, so it was stopped."
            return r
        data = load_json(res.stdout)
        if isinstance(data, list):
            data = data[0] if data else None
        if not isinstance(data, dict):
            r.status, r.reason = "error", short_err(res)
            return r
        r.findings = generic_findings(data, self.id)
        for f in r.findings:
            if f.category == "other":
                f.category = "hidden_behavior"
        risk = data.get("risk_score")
        r.score = None if risk is None else max(0.0, 100.0 - float(risk) * 10)
        r.verdict = "pass" if data.get("passed") else "fail"
        return r


# ---------------------------------------------------------------- trigger routing test
GENERIC_DISTRACTORS = [
    ("pdf", "Read, extract, merge, split or fill PDF files. Use when a PDF is involved."),
    ("docx", "Create or edit Word documents. Use when the user wants a .docx file."),
    ("xlsx", "Create, edit or analyze spreadsheets. Use when a spreadsheet is the input or output."),
    ("code-review", "Review a diff or pull request for bugs and style issues. Use when asked to review code."),
    ("web-research", "Search the web and summarise sources. Use when current information is needed."),
    ("frontend-design", "Design and build web UI with good typography and layout. Use for UI work."),
]


class LLM:
    """Tiny model client: Anthropic API if a key is set, otherwise the local `claude` CLI (your Claude Code login)."""

    def __init__(self) -> None:
        self.key = os.environ.get("ANTHROPIC_API_KEY")
        self.model = os.environ.get("SKILLCHECK_MODEL", "claude-haiku-5-5")
        self.cli = which("claude")
        self.calls = 0

    @property
    def ok(self) -> bool:
        return bool(self.key or self.cli)

    def ask(self, prompt: str, max_tokens: int = 800) -> str:
        self.calls += 1
        if self.key:
            body = json.dumps({"model": self.model, "max_tokens": max_tokens,
                               "messages": [{"role": "user", "content": prompt}]}).encode()
            req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, method="POST",
                                         headers={"x-api-key": self.key, "anthropic-version": "2023-06-01",
                                                  "content-type": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.load(resp)
            return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        # The prompt carries skill text, which is untrusted: no tools, no settings (so no hooks or plugins) and
        # no MCP servers, so the CLI can only answer in text. It goes on stdin, never on the command line.
        env = {k: None for k in os.environ if k == "CLAUDECODE" or k.startswith("CLAUDE_CODE_")}
        with tempfile.TemporaryDirectory(prefix="skillcheck-claude-", ignore_cleanup_errors=True) as config_dir:
            cmd = [self.cli, "-p", "--output-format", "text",
                   "--model", os.environ.get("SKILLCHECK_CLI_MODEL", "haiku"),
                   *locked_args(Path(config_dir)), "--no-session-persistence", "--tools", ""]
            res = stream(cmd, input_text=prompt, timeout=300, env=env)
        if res.rc != 0:
            raise RuntimeError(short_err(res))
        return res.stdout


def _json_from(text: str) -> object:
    m = re.search(r"\{.*\}|\[.*\]", text, re.S)
    return json.loads(m.group(0)) if m else None


class TriggerTest(Adapter):
    id = "trigger-test"
    display = "Trigger routing test"
    kind = "live"
    opt_in = "llm"
    scope = "library"
    description = ("Generates realistic requests for each skill, then asks a model which skill it would load from the "
                   "full catalog. Finds skills that under-trigger, over-trigger, or get stolen by a sibling.")

    def available(self, ctx: Context) -> tuple[bool, str]:
        ok, why = super().available(ctx)
        if ok and not LLM().ok:
            return False, "Needs ANTHROPIC_API_KEY or the claude CLI"
        return ok, why

    def run_library(self, skills: list[Skill], ctx: Context) -> tuple[dict[str, ToolRun], dict]:
        llm = LLM()
        cap = int(os.environ.get("SKILLCHECK_TRIGGER_MAX_SKILLS", "25"))
        catalog = [(s.name, str(s.frontmatter.get("description", ""))[:600]) for s in skills]
        names = {n for n, _ in catalog}
        if len(catalog) < 4:
            catalog += [d for d in GENERIC_DISTRACTORS if d[0] not in names]
        cat_text = "\n".join(f"- {n}: {d}" for n, d in catalog)
        runs: dict[str, ToolRun] = {}
        matrix: dict[str, dict[str, int]] = {}
        for s in skills[:cap]:
            r = self.new_run()
            desc = str(s.frontmatter.get("description", ""))
            try:
                gen = _json_from(llm.ask(
                    "You write test prompts for an AI agent skill.\n"
                    f"Skill name: {s.name}\nSkill description: {desc}\nSkill instructions (excerpt):\n{s.body[:1500]}\n\n"
                    "Write 3 realistic, varied user requests that SHOULD use this skill (do not reuse words from the "
                    "name), and 2 near-miss requests on a related topic that should NOT use it.\n"
                    'Reply with JSON only: {"should": ["..."], "should_not": ["..."]}'))
                should, should_not = list(gen.get("should", []))[:3], list(gen.get("should_not", []))[:2]
                picks: list[tuple[str, str, bool]] = []
                for prompt, expect in [(p, True) for p in should] + [(p, False) for p in should_not]:
                    ans = _json_from(llm.ask(
                        "You are an agent choosing which skill to load. Available skills:\n"
                        f"{cat_text}\n\nUser request: {prompt}\n\n"
                        'Reply with JSON only: {"skill": "<exact skill name or none>"}', max_tokens=60)) or {}
                    picks.append((prompt, str(ans.get("skill", "none")).strip(), expect))
            except Exception as e:  # noqa: BLE001
                r.status, r.reason = "error", f"{type(e).__name__}: {e}"
                runs[s.rel or s.name] = r
                continue
            hits = sum(1 for _, p, e in picks if e and p == s.name)
            false_hits = sum(1 for _, p, e in picks if not e and p == s.name)
            thieves: dict[str, int] = {}
            for _, p, e in picks:
                if e and p != s.name and p != "none":
                    thieves[p] = thieves.get(p, 0) + 1
            matrix[s.name] = thieves
            n_should = max(1, len(should))
            recall = hits / n_should
            r.score = round(100 * (0.8 * recall + 0.2 * (1 - false_hits / max(1, len(should_not)))), 1)
            r.metrics = {"recall": f"{hits}/{len(should)}", "false_triggers": f"{false_hits}/{len(should_not)}",
                         "stolen_by": thieves, "samples": [{"prompt": p, "picked": k, "should_trigger": e}
                                                           for p, k, e in picks]}
            if recall < 0.6:
                r.findings.append(Finding(self.id, "medium", "Under-triggers", "discoverability", rule="recall",
                                          message=f"Picked for only {hits} of {len(should)} requests it should handle.",
                                          remediation="Put the words users actually say into the description."))
            if false_hits:
                r.findings.append(Finding(self.id, "low", "Over-triggers on near-miss requests", "discoverability",
                                          rule="precision", message=f"Picked for {false_hits} request(s) it should not handle.",
                                          remediation="Say what the skill is NOT for in the description."))
            for other, n in thieves.items():
                r.findings.append(Finding(self.id, "medium", f"Trigger collision with '{other}'", "duplication",
                                          rule="collision", message=f"'{other}' was chosen instead {n} time(s).",
                                          remediation="Narrow one of the two descriptions, or merge the skills."))
            r.verdict = "good" if recall >= 0.6 and not false_hits else "needs tuning"
            runs[s.rel or s.name] = r
        return runs, {"trigger_matrix": matrix, "llm_calls": llm.calls,
                      "skills_tested": min(len(skills), cap), "skills_total": len(skills)}
