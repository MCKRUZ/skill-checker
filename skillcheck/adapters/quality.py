"""Structure / quality / duplication adapters (spec validators, SkillEvaluator Tiers 1-2, skill-validator)."""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from ..models import Finding, Skill, ToolRun, categorize
from ..runner import load_json, remove_tree, run, shim_dir, short_err, tree_has_cmd_syntax, which
from .base import Adapter, Context

SE_CATEGORY = {"SECURITY": "", "PII": "secrets", "BANDIT": "code_execution", "GITLEAKS": "secrets",
               "SCHEMA": "structure", "QUALITY": "content", "SCRIPT_LINT": "content", "HARNESS": "structure",
               "LICENSE": "license", "DEPENDENCY": "supply_chain", "UNICODE": "obfuscation", "LINT": "content",
               "RUBRIC_EVAL": "content"}
# SkillEvaluator runs these scanners from its own environment's Scripts folder by absolute path, so the PATH
# shims don't reach them; its *_PATH variables do. Without this, Avast holding those launchers hangs Tier 1.
SE_SCANNER_OVERRIDES = {"SKILLEVALUATOR_BANDIT_PATH": "bandit", "SKILLEVALUATOR_SEMGREP_PATH": "semgrep",
                        "SKILLEVALUATOR_SKILLSPECTOR_PATH": "skillspector"}


def skillevaluator_launch(skill_dir: str) -> dict:
    """`run()` keyword arguments for SkillEvaluator: its *_PATH variables point its nested scanners at the shims
    that run them through their python, and the shim folder goes first on PATH for scanners it looks up by name.
    The shims are batch files, which cmd.exe parses, so neither is used for a skill whose path or file names
    contain cmd.exe syntax: SkillEvaluator then starts its scanners directly."""
    if tree_has_cmd_syntax(skill_dir):
        return {"env": {}, "shims": False}
    folder = shim_dir() if os.name == "nt" else None
    if not folder:
        return {"env": {}, "shims": True}
    return {"env": {var: str(folder / f"{name}.cmd") for var, name in SE_SCANNER_OVERRIDES.items()
                    if os.environ.get(var) is None and (folder / f"{name}.cmd").is_file()},
            "shims": True}


def anthropic_provider_env(ctx: Context) -> dict:
    """The Anthropic key for a SkillEvaluator launch, with the provider named outright: given several providers' keys,
    SkillEvaluator refuses to choose, and given one dead key it picks that. A provider set on the machine still wins."""
    if not ctx.anthropic_key:
        return {}
    return {"ANTHROPIC_API_KEY": ctx.anthropic_key,
            "SKILL_EVAL_LLM_PROVIDER": os.environ.get("SKILL_EVAL_LLM_PROVIDER") or "anthropic"}


QUALITY_CHECK_CATEGORY = {"quality_discoverability": "discoverability", "quality_efficiency": "efficiency",
                          "description_trigger": "discoverability", "rubric_description_clarity": "discoverability",
                          "rubric_trigger_simulation": "discoverability"}


def t1_category(family: str, check: str, message: str) -> str:
    """Each Tier 1 family has a fixed category. Only its security scan is filed by wording; any family it adds
    later is "other" until mapped, so a quality grade can never turn into a security warning."""
    if check in QUALITY_CHECK_CATEGORY:
        return QUALITY_CHECK_CATEGORY[check]
    if SE_CATEGORY.get(family):
        return SE_CATEGORY[family]
    return categorize(check, message) if family == "SECURITY" else "other"


def t1_groups(data: dict) -> list[dict]:
    """Tier 1's findings without two that say nothing about the skill: where skillcheck keeps the copy it checks,
    and a missing author already reported by the spec check."""
    groups = data.get("finding_groups") or []
    author_reported = any("'metadata.author'" in str(g.get("message", "")) for g in groups)
    return [g for g in groups
            if not str(g.get("message", "")).startswith("Skill not in standard location")
            and not (author_reported and g.get("check_name") == "author_missing")]


def t1_severity(family: str, severity: object) -> object:
    """Tier 1 files a writing criterion the skill passed as "low" and one it failed as "medium" or worse. A pass is
    a note, not a problem."""
    return "info" if family == "RUBRIC_EVAL" and str(severity).lower() == "low" else severity


def t1_incomplete(data: dict) -> str:
    """Which of Tier 1's parts didn't run, and what it said about each."""
    parts = []
    for v in data.get("results") or []:
        if isinstance(v, dict) and v.get("status") == "incomplete":
            said = "; ".join((v.get("legacy") or {}).get("warnings") or [])
            parts.append(f"{v.get('validator', '?')} ({said})" if said else str(v.get("validator", "?")))
    if not parts:
        parts = [str(s) for s in data.get("incomplete_scans") or []]
    return "Part of it didn't run: " + ", ".join(parts) if parts else ""


class SkillsRef(Adapter):
    id = "skills-ref"
    display = "Agent Skills reference validator"
    kind = "quality"
    homepage = "https://github.com/agentskills/agentskills"
    install = "uv tool install skills-ref"
    bins = ("agentskills", "skills-ref")
    description = "The open spec's own validator (agentskills.io)."

    def run(self, skill: Skill, ctx: Context) -> ToolRun:
        r = self.new_run()
        res = run([self.binary(), "validate", skill.path], timeout=ctx.timeout)
        text = (res.stdout + "\n" + res.stderr).strip()
        if res.rc == 0:
            r.verdict, r.score = "valid", 100.0
        elif res.rc in (-1, -2):
            r.status, r.reason = "error", short_err(res)
        else:
            r.verdict, r.score = "invalid", 40.0
            # One "- " bullet per error; a YAML error runs on over several lines.
            for error in re.split(r"(?m)^\s*- ", text):
                error = " ".join(error.split())
                if error and not error.lower().startswith(("validation failed", "valid skill", "usage")):
                    r.findings.append(Finding(self.id, "medium", error[:140], "structure",
                                              rule="spec", message=error, file="SKILL.md"))
        return r


class SkillValidator(Adapter):
    id = "skill-validator"
    display = "skill-validator (agent-ecosystem)"
    kind = "quality"
    homepage = "https://github.com/agent-ecosystem/skill-validator"
    install = "go install github.com/agent-ecosystem/skill-validator/cmd/skill-validator@latest"
    bins = ("skill-validator",)
    description = "Structure, token counts, content density, cross-language contamination."

    def run(self, skill: Skill, ctx: Context) -> ToolRun:
        r = self.new_run()
        res = run([self.binary(), "check", skill.path, "--skip", "links", "--max-depth", "0", "-o", "json"],
                  timeout=ctx.timeout)
        data = load_json(res.stdout)
        if isinstance(data, list):
            data = data[0] if data else None
        if not isinstance(data, dict):
            r.status, r.reason = "error", short_err(res)
            return r
        out = ctx.raw_path(skill, self.id)
        out.write_text(json.dumps(data, indent=1), encoding="utf-8")
        r.raw_file = str(out)
        for it in data.get("results", []):
            lvl = it.get("level", "pass")
            if lvl in ("pass", "info"):
                continue
            cat = categorize(it.get("category"), it.get("message"))
            if cat not in ("structure", "efficiency", "content", "discoverability", "license"):
                cat = "structure"     # this tool lints structure; keyword matches like "script" are not threats
            r.findings.append(Finding(self.id, "high" if lvl == "error" else "low", it.get("message", "")[:140],
                                      cat, rule=it.get("category", ""),
                                      message=it.get("message", ""), file=it.get("file") or ""))
        ca = data.get("content_analysis") or {}
        cont = data.get("contamination_analysis") or {}
        tok = (data.get("token_counts") or {}).get("total")
        if cont.get("contamination_level") == "high":
            r.findings.append(Finding(self.id, "low", "High cross-language contamination", "content",
                                      rule="contamination", message="Mixes many languages/stacks; may confuse the agent."))
        r.metrics = {"tokens": tok, "word_count": ca.get("word_count"),
                     "information_density": ca.get("information_density"),
                     "instruction_specificity": ca.get("instruction_specificity"),
                     "imperative_ratio": ca.get("imperative_ratio"),
                     "contamination": cont.get("contamination_level")}
        r.verdict = "pass" if data.get("passed") else "fail"
        r.score = max(0.0, 100.0 - 25 * int(data.get("errors") or 0) - 5 * int(data.get("warnings") or 0))
        return r


class SkillEvaluatorT1(Adapter):
    id = "skillevaluator-t1"
    display = "NVIDIA SkillEvaluator Tier 1"
    kind = "quality"
    homepage = "https://github.com/NVIDIA/skillevaluator"
    install = "uv tool install --python 3.13 skillevaluator"
    bins = ("skillevaluator",)
    description = ("Schema, quality score (correctness/discoverability/reliability/efficiency), PII, secrets "
                   "(gitleaks), Bandit, licence, Unicode, harness compatibility.")

    def run(self, skill: Skill, ctx: Context) -> ToolRun:
        r = self.new_run()
        outdir = Path(tempfile.mkdtemp(prefix="se-t1-"))
        cmd = [self.binary(), "tier1", skill.path, "-r", "json", "-o", str(outdir)]
        launch = skillevaluator_launch(skill.path)
        if not ctx.llm:
            cmd.append("--no-llm")
        else:
            launch["env"] = {**launch["env"], **anthropic_provider_env(ctx)}
        res = run(cmd, timeout=max(ctx.timeout, 600), **launch)
        reports = list(outdir.rglob("*tier1*.json")) or list(outdir.rglob("*.json"))
        data = load_json(reports[0]) if reports else None
        if not isinstance(data, dict):
            r.status, r.reason = "error", short_err(res)
            remove_tree(outdir)
            return r
        out = ctx.raw_path(skill, self.id)
        shutil.copy(reports[0], out)
        remove_tree(outdir)
        r.raw_file = str(out)
        # Its "Security Scan" validator *is* SkillSpector; when SkillSpector runs on its own we drop the
        # duplicate so one engine is not counted twice in the consensus view.
        dedupe_security = bool(which("skillspector")) and "skillspector" not in ctx.skip
        dropped = 0
        for g in t1_groups(data):
            cat_key = str(g.get("category", "")).upper()
            if g.get("check_name") == "llm_unavailable":
                # Its AI judge could not run (no provider, a rejected key): a gap in this run, not a finding.
                r.reason = f"Its AI judge didn't run: {g.get('message', '')}"
                continue
            if cat_key == "SECURITY" and dedupe_security:
                dropped += 1
                continue
            occ = (g.get("occurrences") or [{}])[0]
            fpath = str(occ.get("file_path") or "")
            if fpath.startswith(skill.path):
                fpath = Path(fpath).relative_to(skill.path).as_posix() if fpath != skill.path else ""
            cat = t1_category(cat_key, str(g.get("check_name", "")), str(g.get("message", "")))
            r.findings.append(Finding(self.id, t1_severity(cat_key, g.get("severity")),
                                      str(g.get("message", ""))[:140], cat,
                                      rule=f"{cat_key}:{g.get('check_name', '')}", message=g.get("message", ""),
                                      file=fpath, line=occ.get("line_number"),
                                      remediation=g.get("suggestion") or ""))
        qs = (data.get("quality_summary") or [{}])[0]
        dims = {k: v.get("score") for k, v in (qs.get("dimensions") or {}).items()}
        r.score = qs.get("overall_score")
        r.verdict = data.get("overall_status", "")
        if r.verdict == "incomplete":
            r.reason = "; ".join(filter(None, [t1_incomplete(data), r.reason]))
        r.metrics = {"grade": qs.get("grade"), "dimensions": dims, "skill_type": qs.get("skill_type"),
                     "tokens": (qs.get("metrics") or {}).get("total_tokens"),
                     "security_findings_deduplicated": dropped}
        return r


class SkillEvaluatorT2(Adapter):
    id = "skillevaluator-t2"
    display = "NVIDIA SkillEvaluator Tier 2 (dedup)"
    kind = "dedup"
    homepage = "https://github.com/NVIDIA/skillevaluator"
    install = "uv tool install --python 3.13 skillevaluator"
    bins = ("skillevaluator",)
    opt_in = "llm"    # sends skill text to an embeddings API
    env_any = ("NVIDIA_API_KEY", "OPENROUTER_API_KEY", "OPENAI_API_KEY", "SKILL_EVAL_EMBEDDING_PROVIDER")
    description = ("Embedding similarity to find repeated guidance inside a skill "
                   "(needs an NVIDIA, OpenRouter or OpenAI key).")

    def env_ok(self, ctx: Context | None) -> bool:
        return bool(ctx and ctx.openrouter_key) or super().env_ok(ctx)

    def available(self, ctx: Context) -> tuple[bool, str]:
        ok, why = super().available(ctx)
        if ok and self._via_openrouter(ctx) and not (ctx.anthropic_key or os.environ.get("SKILL_EVAL_LLM_PROVIDER")):
            return False, "Needs an Anthropic key too: Tier 2 won't start without an AI provider set"
        return ok, why

    @staticmethod
    def _via_openrouter(ctx: Context) -> bool:
        chosen = os.environ.get("SKILL_EVAL_EMBEDDING_PROVIDER") or os.environ.get("NVIDIA_API_KEY")
        return bool(ctx.openrouter_key) and not chosen

    def _provider_env(self, ctx: Context) -> dict:
        if os.environ.get("SKILL_EVAL_EMBEDDING_PROVIDER"):
            return {}
        if not self._via_openrouter(ctx):
            return {"SKILL_EVAL_EMBEDDING_PROVIDER": "nv_build" if os.environ.get("NVIDIA_API_KEY") else "openai"}
        env = {"SKILL_EVAL_EMBEDDING_PROVIDER": "openai-compatible",
               "SKILL_EVAL_EMBEDDING_API_KEY": ctx.openrouter_key,
               "SKILL_EVAL_EMBEDDING_BASE_URL": "https://openrouter.ai/api/v1",
               "SKILL_EVAL_EMBEDDING_MODEL": "openai/text-embedding-3-small"}
        # Tier 2 refuses to start without a chat provider, though its dedup check only embeds.
        return {**env, **anthropic_provider_env(ctx)}

    def run(self, skill: Skill, ctx: Context) -> ToolRun:
        r = self.new_run()
        outdir = Path(tempfile.mkdtemp(prefix="se-t2-"))
        launch = skillevaluator_launch(skill.path)
        launch = {**launch, "env": {**launch["env"], **self._provider_env(ctx)}}
        res = run([self.binary(), "tier2", skill.path, "-r", "json", "-o", str(outdir)], timeout=max(ctx.timeout, 600),
                  **launch)
        reports = list(outdir.rglob("*.json"))
        data = load_json(reports[0]) if reports else None
        if not isinstance(data, dict):
            r.status, r.reason = "error", short_err(res)
            remove_tree(outdir)
            return r
        out = ctx.raw_path(skill, self.id)
        shutil.copy(reports[0], out)
        remove_tree(outdir)
        r.raw_file = str(out)
        groups = data.get("finding_groups")
        if isinstance(groups, list):
            for g in groups:
                r.findings.append(Finding(self.id, g.get("severity"), str(g.get("message", ""))[:140], "duplication",
                                          rule=str(g.get("check_name", "")), message=g.get("message", ""),
                                          remediation=g.get("suggestion") or ""))
        else:
            from .security import generic_findings
            r.findings = [f for f in generic_findings(data, self.id)]
            for f in r.findings:
                f.category = "duplication"
        r.verdict = data.get("overall_status", "")
        return r
