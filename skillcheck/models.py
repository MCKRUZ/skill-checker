"""Normalized data model shared by every adapter and by the report.

Every tool, whatever its native output, is translated into ToolRun + Finding
objects so the dashboard can compare them side by side.
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import Any

SEVERITIES = ["critical", "high", "medium", "low", "info"]
SEVERITY_RANK = {s: i for i, s in enumerate(SEVERITIES)}  # lower = worse

# Kinds of check, in the order the dashboard shows them.
KINDS = {
    "security": "Security",
    "quality": "Structure & quality",
    "efficiency": "Efficiency",
    "dedup": "Duplication & overlap",
    "reputation": "Registry reputation",
    "live": "Live evaluation",
}

# Common threat / issue taxonomy every tool's categories are mapped onto.
CATEGORIES = {
    "prompt_injection": "Prompt injection",
    "hidden_behavior": "Hidden behaviour",
    "exfiltration": "Data exfiltration",
    "credential_access": "Credential access",
    "code_execution": "Dangerous code execution",
    "remote_payload": "Remote payload / download",
    "obfuscation": "Obfuscation",
    "secrets": "Hard-coded secrets / PII",
    "privacy": "Personal details",
    "supply_chain": "Supply chain & dependencies",
    "privilege": "Privilege & permissions",
    "network": "Network egress",
    "structure": "Structure & spec",
    "discoverability": "Trigger & description",
    "content": "Content quality",
    "efficiency": "Token efficiency",
    "duplication": "Duplication & overlap",
    "license": "License",
    "reputation": "Reputation",
    "other": "Other",
}


def norm_severity(value: Any) -> str:
    v = str(value or "info").strip().lower()
    aliases = {
        "error": "high",
        "warning": "medium",
        "warn": "medium",
        "moderate": "medium",
        "minor": "low",
        "note": "info",
        "informational": "info",
        "none": "info",
        "pass": "info",
        "fail": "high",
    }
    v = aliases.get(v, v)
    return v if v in SEVERITY_RANK else "info"


def categorize(*texts: Any) -> str:
    """Map a tool's free-form category / rule id / message onto CATEGORIES."""
    t = " ".join(str(x) for x in texts if x).lower()
    rules = [
        ("prompt_injection", ["prompt_injection", "prompt injection", "instruction override", "ignore all previous",
                              "ignore previous", "jailbreak", "sg08-ignore", "tool poisoning"]),
        ("hidden_behavior", ["hide", "conceal", "do not tell", "lie about", "deceiv", "covert", "misalign"]),
        ("credential_access", ["credential", "ssh", "id_rsa", ".aws", "keychain", "token theft", "cred_",
                               "config directory", "env variable harvesting"]),
        ("exfiltration", ["exfil", "data flow", "taint", "upload", "data_exfiltration", "leak"]),
        ("privilege", ["persistence", "cron", "startup script"]),
        ("remote_payload", ["download", "curl", "wget", "| sh", "remote payload", "install.sh"]),
        ("obfuscation", ["obfusc", "base64", "encoded", "unicode", "homoglyph", "invisible"]),
        ("code_execution", ["command_injection", "code execution", "code_execution", "exec(", "eval", "shell",
                            "subprocess", "os.system", "dangerous code", "bandit", "command injection"]),
        ("secrets", ["secret", "api key", "apikey", "gitleaks", "pii", "password", "hardcoded"]),
        ("supply_chain", ["supply chain", "supply_chain", "dependency", "osv", "cve-", "package", "pinning"]),
        ("privilege", ["privilege", "permission", "least privilege", "sudo", "chmod", "allowed-tools"]),
        ("network", ["network", "egress", "url", "domain", "http"]),
        ("license", ["license", "licence"]),
        ("duplication", ["duplicate", "dedup", "similar", "overlap", "redundan"]),
        ("discoverability", ["description", "trigger", "discoverab", "when to use"]),
        ("efficiency", ["token", "efficien", "length", "too long", "size"]),
        ("structure", ["frontmatter", "schema", "structure", "manifest", "spec", "name", "layout", "orphan",
                       "markdown", "link"]),
        ("content", ["quality", "example", "content", "instruction", "lint", "error handling"]),
    ]
    for cat, keys in rules:
        if any(k in t for k in keys):
            return cat
    return "other"


@dataclass
class Finding:
    tool: str
    severity: str
    title: str
    category: str = "other"
    rule: str = ""
    message: str = ""
    file: str = ""
    line: int | None = None
    evidence: str = ""
    remediation: str = ""
    checked: str = ""    # why the owner marked this as not a problem; a checked finding counts toward nothing
    look: dict[str, Any] = field(default_factory=dict)   # what the second look said about it (service/looks.py)

    def __post_init__(self) -> None:
        self.severity = norm_severity(self.severity)
        if self.category not in CATEGORIES:
            self.category = categorize(self.category, self.rule, self.title, self.message)
        if self.evidence and len(self.evidence) > 300:
            self.evidence = self.evidence[:297] + "..."

    @property
    def cleared(self) -> bool:
        """Read and found harmless, by the owner or by a second look allowed to decide: it counts toward nothing."""
        return bool(self.checked or self.look.get("cleared"))


@dataclass
class ToolRun:
    tool: str            # adapter id, e.g. "cisco"
    display: str         # human name, e.g. "Cisco skill-scanner"
    kind: str            # one of KINDS
    status: str = "ok"   # ok | skipped | error
    reason: str = ""     # why skipped / error text
    duration_s: float = 0.0
    findings: list[Finding] = field(default_factory=list)
    score: float | None = None      # tool's own 0-100 score where it has one (100 = best)
    verdict: str = ""               # tool's own verdict, e.g. SAFE / DO_NOT_INSTALL / pass
    metrics: dict[str, Any] = field(default_factory=dict)
    links: dict[str, str] = field(default_factory=dict)
    raw_file: str = ""              # path to the tool's raw output, kept for drill-down

    @property
    def flagged(self) -> bool:
        return any(SEVERITY_RANK[f.severity] <= SEVERITY_RANK["high"] for f in self.open_findings)

    @property
    def open_findings(self) -> list[Finding]:
        return [f for f in self.findings if not f.cleared]

    def counts(self) -> dict[str, int]:
        c = {s: 0 for s in SEVERITIES}
        for f in self.open_findings:
            c[f.severity] += 1
        return c


@dataclass
class Skill:
    name: str
    path: str
    rel: str = ""                       # path relative to the target root
    frontmatter: dict[str, Any] = field(default_factory=dict)
    body: str = ""
    files: list[str] = field(default_factory=list)
    source: dict[str, Any] = field(default_factory=dict)   # github owner/repo/sha/url when remote
    label: str = ""                     # "A"/"B" in compare mode


@dataclass
class SkillResult:
    skill: Skill
    runs: list[ToolRun] = field(default_factory=list)
    scores: dict[str, Any] = field(default_factory=dict)
    verdict: str = ""
    verdict_reasons: list[str] = field(default_factory=list)
    second_look: dict[str, Any] = field(default_factory=dict)   # whether one was taken, and what it cost


@dataclass
class Report:
    mode: str                     # single | library | compare
    target: str
    generated_at: str
    results: list[SkillResult] = field(default_factory=list)
    library: dict[str, Any] = field(default_factory=dict)
    compare: dict[str, Any] = field(default_factory=dict)
    environment: dict[str, Any] = field(default_factory=dict)
    tools: list[dict[str, Any]] = field(default_factory=list)


def skill_result(data: dict) -> SkillResult:
    """A result read back from a saved report, ready to score again."""
    def known(kind: type, values: dict) -> dict:
        return {f.name: values[f.name] for f in dataclasses.fields(kind) if f.name in values}

    runs = [ToolRun(**{**known(ToolRun, r), "findings": [Finding(**known(Finding, f)) for f in r.get("findings", [])]})
            for r in data["runs"]]
    return SkillResult(**{**known(SkillResult, data), "skill": Skill(**known(Skill, data["skill"])), "runs": runs})


def to_dict(obj: Any) -> Any:
    if dataclasses.is_dataclass(obj):
        d = {f.name: to_dict(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
        if isinstance(obj, ToolRun):
            d["counts"] = obj.counts()
            d["flagged"] = obj.flagged
        return d
    if isinstance(obj, (list, tuple)):
        return [to_dict(x) for x in obj]
    if isinstance(obj, dict):
        return {k: to_dict(v) for k, v in obj.items()}
    return obj
