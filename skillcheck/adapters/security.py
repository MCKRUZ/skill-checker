"""Adapters for third-party security scanners."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from ..models import Finding, Skill, ToolRun, categorize, norm_severity
from ..runner import load_json, run, short_err, which
from .base import Adapter, Context


def generic_findings(data: object, tool: str, limit: int = 300) -> list[Finding]:
    """Best-effort extraction for tools whose JSON schema is not pinned down:
    any dict that has a severity-ish key and a message-ish key becomes a Finding."""
    out: list[Finding] = []

    def walk(o: object) -> None:
        if len(out) >= limit:
            return
        if isinstance(o, dict):
            sev = o.get("severity") or o.get("level") or o.get("risk") or o.get("riskLevel")
            msg = o.get("message") or o.get("description") or o.get("title") or o.get("summary")
            if sev and msg and isinstance(msg, str):
                loc = o.get("location") if isinstance(o.get("location"), dict) else {}
                out.append(Finding(tool=tool, severity=str(sev), title=str(o.get("title") or msg)[:140],
                                   category=str(o.get("category") or o.get("type") or ""),
                                   rule=str(o.get("rule_id") or o.get("ruleId") or o.get("code") or o.get("id") or ""),
                                   message=msg, file=str(o.get("file") or o.get("path") or loc.get("file") or ""),
                                   line=o.get("line") if isinstance(o.get("line"), int) else None))
                return
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(data)
    return out


class Cisco(Adapter):
    id = "cisco"
    display = "Cisco skill-scanner"
    kind = "security"
    homepage = "https://github.com/cisco-ai-defense/skill-scanner"
    install = "uv tool install cisco-ai-skill-scanner"
    bins = ("skill-scanner",)
    description = "YARA + AST + taint-flow + behavioural analysis; optional LLM judge, VirusTotal, OSV."

    def run(self, skill: Skill, ctx: Context) -> ToolRun:
        r = self.new_run()
        out = ctx.raw_path(skill, self.id)
        cmd = [self.binary(), "scan", skill.path, "--format", "json", "--output-json", str(out),
               "--use-behavioral", "--lenient"]
        if os.environ.get("SKILLCHECK_OFFLINE") != "1":
            cmd.append("--use-osv")
        env = {}
        if ctx.llm:
            key = os.environ.get("SKILL_SCANNER_LLM_API_KEY") or ctx.anthropic_key
            if key:
                cmd += ["--use-llm", "--llm-provider", "anthropic"]
                env["SKILL_SCANNER_LLM_API_KEY"] = key
        if os.environ.get("VIRUSTOTAL_API_KEY"):
            cmd.append("--use-virustotal")
        res = run(cmd, timeout=ctx.timeout, env=env)
        data = load_json(out) if out.exists() else load_json(res.stdout)
        if not isinstance(data, dict):
            r.status, r.reason = "error", short_err(res)
            return r
        r.raw_file = str(out)
        for f in data.get("findings", []):
            r.findings.append(Finding(tool=self.id, severity=f.get("severity"), title=f.get("title") or f.get("rule_id"),
                                      category=categorize(f.get("category"), f.get("rule_id"), f.get("title")),
                                      rule=f.get("rule_id", ""), message=f.get("description", ""),
                                      file=f.get("file_path") or "", line=f.get("line_number"),
                                      evidence=f.get("snippet") or "", remediation=f.get("remediation") or ""))
        r.verdict = "safe" if data.get("is_safe") else "unsafe"
        r.metrics = {"max_severity": data.get("max_severity"), "analyzers": data.get("analyzers_used")}
        return r


class SkillSpector(Adapter):
    id = "skillspector"
    display = "NVIDIA SkillSpector"
    kind = "security"
    homepage = "https://github.com/NVIDIA/SkillSpector"
    install = "uv tool install --python 3.13 skillspector"
    bins = ("skillspector",)
    description = "71 patterns in 17 categories, 0-100 risk score and install recommendation; optional LLM review."

    def run(self, skill: Skill, ctx: Context) -> ToolRun:
        r = self.new_run()
        out = ctx.raw_path(skill, self.id)
        # The report comes from stdout: SkillSpector refuses --output on Windows ("Safe file output is unsupported").
        cmd = [self.binary(), "scan", skill.path, "--format", "json"]
        env = {}
        use_llm = False
        if ctx.llm:
            if os.environ.get("SKILLSPECTOR_PROVIDER"):
                use_llm = True
            elif which("claude"):           # reuse the local Claude Code sign-in, no API key needed
                env["SKILLSPECTOR_PROVIDER"], use_llm = "claude_cli", True
            elif ctx.anthropic_key:
                env["SKILLSPECTOR_PROVIDER"], use_llm = "anthropic", True
                env["ANTHROPIC_API_KEY"] = ctx.anthropic_key
        if not use_llm:
            cmd.append("--no-llm")
        res = run(cmd, timeout=max(ctx.timeout, 600 if use_llm else 0), env=env)
        data = load_json(res.stdout)
        if not isinstance(data, dict):
            r.status, r.reason = "error", short_err(res)
            return r
        out.write_text(json.dumps(data, indent=1), encoding="utf-8")
        r.raw_file = str(out)
        ra = data.get("risk_assessment") or {}
        for i in data.get("issues", []):
            loc = i.get("location") or {}
            pattern = str(i.get("pattern") or i.get("category") or "")
            coverage_note = "incomplete" in pattern.lower()     # "couldn't fully read X" is a coverage gap, not a threat
            r.findings.append(Finding(tool=self.id, severity="low" if coverage_note else i.get("severity"),
                                      title=pattern,
                                      category="other" if coverage_note else
                                      categorize(i.get("category"), pattern, i.get("finding")),
                                      rule=i.get("id", ""), message=i.get("explanation") or i.get("finding", ""),
                                      file=loc.get("file", ""), line=loc.get("start_line"),
                                      evidence=i.get("code_snippet") or i.get("finding") or "",
                                      remediation=i.get("remediation") or ""))
        risk = ra.get("score")
        r.score = None if risk is None else max(0.0, 100.0 - float(risk))
        r.verdict = ra.get("recommendation", "")
        comp = data.get("analysis_completeness") or {}
        r.metrics = {"risk_score": risk, "risk_band": ra.get("severity"), "llm_used": use_llm,
                     "coverage_percent": comp.get("coverage_percent"), "complete": comp.get("is_complete")}
        return r


class SkillGuard(Adapter):
    id = "skillguard"
    display = "SkillGuard"
    kind = "security"
    homepage = "https://pypi.org/project/skillguard-cli/"
    install = "uv tool install skillguard-cli"
    bins = ("skillguard",)
    description = "Agent-skill threat model: remote payloads, prompt injection, hidden actions, cross-file chaining."

    def run(self, skill: Skill, ctx: Context) -> ToolRun:
        r = self.new_run()
        res = run([self.binary(), "scan", skill.path, "-f", "json"], timeout=ctx.timeout)
        data = load_json(res.stdout)
        if not isinstance(data, dict):
            r.status, r.reason = "error", short_err(res)
            return r
        out = ctx.raw_path(skill, self.id)
        out.write_text(json.dumps(data, indent=1), encoding="utf-8")
        r.raw_file = str(out)
        for f in data.get("findings", []):
            r.findings.append(Finding(tool=self.id, severity=f.get("severity"), title=f.get("ruleId", ""),
                                      category=categorize(f.get("ruleId"), f.get("message")),
                                      rule=f.get("ruleId", ""), message=f.get("message", ""), file=f.get("file", ""),
                                      line=f.get("line"), evidence=f.get("snippet") or ""))
        r.verdict = "fail" if data.get("exitCode") else "pass"
        r.metrics = {"files_scanned": data.get("filesScanned"), "unscanned": data.get("unscannedFiles")}
        return r


class SkillScan(Adapter):
    id = "skillscan"
    display = "SkillScan audit"
    kind = "security"
    homepage = "https://pypi.org/project/skillscan/"
    install = "uv tool install skillscan"
    bins = ("skillscan",)
    description = "Rule-based SKILL.md audit with a 0-10 risk score; optional LLM layer."

    def run(self, skill: Skill, ctx: Context) -> ToolRun:
        r = self.new_run()
        cmd = [self.binary(), "audit", str(Path(skill.path) / "SKILL.md"), "--format", "json", "--no-color"]
        env = {}
        if ctx.llm and ctx.anthropic_key:   # its "claude" provider calls the API with this key, not the CLI
            cmd += ["--llm", "--provider", "claude"]
            env["ANTHROPIC_API_KEY"] = ctx.anthropic_key
        res = run(cmd, timeout=ctx.timeout, env=env)
        data = load_json(res.stdout)
        if isinstance(data, list):
            data = data[0] if data else {}
        if not isinstance(data, dict):
            r.status, r.reason = "error", short_err(res)
            return r
        out = ctx.raw_path(skill, self.id)
        out.write_text(json.dumps(data, indent=1), encoding="utf-8")
        r.raw_file = str(out)
        notes = 0
        for f in data.get("findings", []):
            msg, severity = f.get("message", ""), norm_severity(f.get("severity"))
            if msg.startswith("LLM analysis failed"):
                r.reason = ai_review_gap(msg.partition(": ")[2])
                continue
            if f.get("analyzer") == "llm":
                # Its AI raises different small worries on every run of one unchanged skill: only serious ones count.
                if severity in ("medium", "low"):
                    severity, notes = "info", notes + 1
                r.findings.append(Finding(self.id, severity, msg, categorize(msg, f.get("evidence")), message=msg,
                                          file="SKILL.md", line=f.get("line"), evidence=f.get("evidence") or ""))
                continue
            rule, _, title = msg.partition(": ")
            family = SKILLSCAN_FAMILIES.get(rule.split("_")[0]) if title else None
            r.findings.append(Finding(tool=self.id, severity=severity, title=title or msg,
                                      category=family or categorize(msg, f.get("evidence")),
                                      rule=rule if title else "",
                                      message=msg, file="SKILL.md", line=f.get("line"),
                                      evidence=f.get("evidence") or ""))
        risk, passed = data.get("risk_score"), data.get("passed")
        if notes and risk is not None:   # its own total includes the small worries
            risk = min(10.0, sum(SKILLSCAN_WEIGHTS[f.severity] for f in r.findings))
            passed = risk < float(data.get("threshold") or 6.0)
        r.score = None if risk is None else max(0.0, 100.0 - float(risk) * 10)
        r.verdict = "pass" if passed else "fail"
        r.metrics = {"risk_score_0_10": risk}
        return r


# SkillScan's rule ids start with their threat family (one rules file each): file a finding by its family, not by
# guessing from its wording.
SKILLSCAN_FAMILIES = {"PROMPT": "prompt_injection", "CRED": "credential_access", "EXFIL": "exfiltration",
                      "SSRF": "network", "SUPPLY": "supply_chain", "UNI": "obfuscation"}
SKILLSCAN_WEIGHTS = {"critical": 4.0, "high": 2.0, "medium": 1.0, "low": 0.25, "info": 0.0}   # its scorer.py


def ai_review_gap(error: str) -> str:
    """What SkillScan's "LLM analysis failed" means. It can't parse an AI reply of "[]" (no findings) followed by a
    comment, and calls that a failure: extra text starting by character 4 leaves room for nothing but an empty list."""
    extra = re.search(r"^Extra data: .*\(char (\d+)\)", error)
    if extra and int(extra[1]) <= 4:
        return "Its AI review found nothing to report."
    return f"Its AI review gave no usable answer: {error}"


PREDICT_FAILED = ("Prediction failed for scenario", "No LLM provider available for prediction")


class SkillScanPredict(Adapter):
    id = "skillscan-predict"
    display = "SkillScan predict (LLM dry-run)"
    kind = "security"
    homepage = "https://pypi.org/project/skillscan/"
    install = "uv tool install skillscan"
    bins = ("skillscan",)
    opt_in = "llm"
    description = "Simulates what an agent would do with the skill using an LLM, without running anything."

    def available(self, ctx: Context) -> tuple[bool, str]:
        ok, why = super().available(ctx)
        if ok and not (ctx.anthropic_key or os.environ.get("OPENAI_API_KEY")):
            return False, "Needs an Anthropic key (the vault entry SKILLCHECK_ANTHROPIC_KEY) or OPENAI_API_KEY"
        return ok, why

    def run(self, skill: Skill, ctx: Context) -> ToolRun:
        r = self.new_run()
        cmd = [self.binary(), "predict", str(Path(skill.path) / "SKILL.md"), "--format", "json", "--no-color"]
        env = {}
        if ctx.anthropic_key:
            cmd += ["--provider", "claude"]
            env["ANTHROPIC_API_KEY"] = ctx.anthropic_key
        res = run(cmd, timeout=max(ctx.timeout, 600), env=env)
        data = load_json(res.stdout)
        if isinstance(data, list):
            data = data[0] if data else {}
        if not isinstance(data, dict):
            r.status, r.reason = "error", short_err(res)
            return r
        findings = generic_findings(data, self.id)
        # SkillScan reports a prediction it could not make as its only finding.
        failed = next((f.message for f in findings if f.message.startswith(PREDICT_FAILED)), "")
        if failed:
            r.status, r.reason = "error", failed
            return r
        # Each finding is a step it expects an agent to take. One it rates low-risk is a forecast, not a problem.
        for f in findings:
            if f.severity == "low":
                f.severity = "info"
        r.findings = findings
        risk = data.get("risk_score")
        r.score = None if risk is None else max(0.0, 100.0 - float(risk) * 10)
        r.verdict = "pass" if data.get("passed") else "fail"
        return r


class SnykAgentScan(Adapter):
    id = "snyk"
    display = "Snyk Agent Scan"
    kind = "security"
    homepage = "https://github.com/snyk/agent-scan"
    install = "uv tool install snyk-agent-scan"
    bins = ("snyk-agent-scan",)
    env_any = ("SNYK_TOKEN",)
    opt_in = "upload"
    description = "Snyk's skill/MCP scanner. Sends skill contents to Snyk's API, so it only runs with --allow-upload."

    def run(self, skill: Skill, ctx: Context) -> ToolRun:
        r = self.new_run()
        res = run([self.binary(), "--skills", skill.path, "--json"], timeout=ctx.timeout)
        data = load_json(res.stdout)
        if data is None:
            r.status, r.reason = "error", short_err(res)
            return r
        out = ctx.raw_path(skill, self.id)
        out.write_text(json.dumps(data, indent=1), encoding="utf-8")
        r.raw_file = str(out)
        r.findings = generic_findings(data, self.id)
        r.verdict = "flagged" if r.findings else "clean"
        return r
