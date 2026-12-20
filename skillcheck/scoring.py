"""Turns many tools' findings into a few honest numbers and one verdict.

Design rules:
* Findings from different tools about the same thing (same file, nearby line, same category) are
  clustered, so one issue reported by four scanners costs points once - but counts as *confirmed*.
* The verdict leans on agreement between independent engines, because single scanners have
  both false positives and false negatives.
* A finding its owner marked as not a problem, or a second look cleared, stays in the report but counts toward
  nothing. The verdict without any of that is always shown too.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import replace

from .models import SEVERITY_RANK, SkillResult, ToolRun

SECURITY_CATS = {"prompt_injection", "hidden_behavior", "exfiltration", "credential_access", "code_execution",
                 "remote_payload", "obfuscation", "secrets", "supply_chain", "privilege", "network"}
# Non-security-kind tools whose security categories come from real security engines (gitleaks, Bandit, PII scan).
SECURITY_CAPABLE = {"skillevaluator-t1"}
PENALTY = {"critical": 40, "high": 20, "medium": 6, "low": 1.5, "info": 0}


def cluster_security(result: SkillResult) -> list[dict]:
    clusters: list[dict] = []
    for run in result.runs:
        if run.status != "ok":
            continue
        if run.kind != "security" and run.tool not in SECURITY_CAPABLE:
            continue
        for f in run.open_findings:
            if f.category not in SECURITY_CATS or f.severity == "info":
                continue
            shown = (f.file or "").replace("\\", "/").split("/")[-1]
            file = shown.lower()
            placed = None
            for c in clusters:
                if c["category"] != f.category or c["file"] != file:
                    continue
                # A finding with no line only merges with other line-less findings in the same file; otherwise
                # lines must be within 2 of each other. This stops vague findings swallowing specific ones.
                if (c["anchor"] is None) != (f.line is None):
                    continue
                if f.line is None or abs(c["anchor"] - f.line) <= 2:
                    placed = c
                    break
            if placed is None:
                placed = {"category": f.category, "file": file, "display_file": shown, "line": f.line, "anchor": f.line, "severity": f.severity,
                          "tools": set(), "titles": []}
                clusters.append(placed)
            placed["tools"].add(run.tool)
            placed["titles"].append(f"{run.display}: {f.title}")
            if SEVERITY_RANK[f.severity] < SEVERITY_RANK[placed["severity"]]:
                placed["severity"] = f.severity
            if not placed.get("display_file") and shown:
                placed["display_file"] = shown
            if placed["line"] is None and f.line is not None:
                placed["line"] = f.line
    for c in clusters:
        c["tools"] = sorted(c["tools"])
        c["confirmations"] = len(c["tools"])
    clusters.sort(key=lambda c: (SEVERITY_RANK[c["severity"]], -c["confirmations"]))
    return clusters


def category_matrix(result: SkillResult) -> dict:
    """category -> tool -> worst severity (for the consensus heat grid)."""
    m: dict[str, dict[str, str]] = defaultdict(dict)
    for run in result.runs:
        if run.status != "ok":
            continue
        for f in run.open_findings:
            cur = m[f.category].get(run.tool)
            if cur is None or SEVERITY_RANK[f.severity] < SEVERITY_RANK[cur]:
                m[f.category][run.tool] = f.severity
    return {k: dict(v) for k, v in m.items()}


def _avg(xs: list[float]) -> float | None:
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 1) if xs else None


def _all_checked(run: ToolRun) -> bool:
    """Whether everything behind a tool's own "do not install" has been read and cleared."""
    return any(f.cleared for f in run.findings) and all(f.severity == "info" for f in run.open_findings)


def _without_marks(result: SkillResult) -> str:
    """The verdict if nothing had been cleared, so a report never hides what the scanners said."""
    plain = replace(result, runs=[replace(r, findings=[replace(f, checked="", look={}) for f in r.findings])
                                  for r in result.runs])
    score(plain)
    return plain.verdict


def score(result: SkillResult) -> None:
    ok_runs = [r for r in result.runs if r.status == "ok"]
    sec_runs = [r for r in ok_runs if r.kind == "security"]
    clusters = cluster_security(result)
    sec = 100.0
    for c in clusters:
        sec -= PENALTY[c["severity"]] * (1.0 if c["confirmations"] > 1 else 0.5)   # unconfirmed issues cost half
    security_score = round(max(0.0, sec), 1) if sec_runs else None
    # The pass/fail spec validator counts half as much as tools that actually grade quality.
    qw = [(r.score, 0.5 if r.tool == "skills-ref" else 1.0)
          for r in ok_runs if r.kind == "quality" and r.score is not None]
    quality_score = round(sum(s * w for s, w in qw) / sum(w for _, w in qw), 1) if qw else None
    rep_runs = [r for r in ok_runs if r.kind == "reputation"]
    rep_score = _avg([r.score for r in rep_runs if r.score is not None])
    live_score = _avg([r.score for r in ok_runs if r.kind == "live" and r.score is not None])
    # Shown beside the others and used nowhere below: what a skill costs says nothing about whether it is safe.
    efficiency_score = _avg([r.score for r in ok_runs if r.kind == "efficiency" and r.score is not None])
    dedup_pen = sum(1 for r in ok_runs for f in r.open_findings if f.category == "duplication" and f.severity != "info")

    flaggers = sorted({r.display for r in sec_runs if r.flagged})
    reasons: list[str] = []
    verdict = "PASS"
    confirmed_crit = [c for c in clusters if c["severity"] == "critical" and c["confirmations"] >= 2]
    dni = [r.display for r in sec_runs if str(r.verdict).upper() == "DO_NOT_INSTALL" and not _all_checked(r)]
    single_crit = [c for c in clusters if c["severity"] == "critical" and c["confirmations"] == 1]
    if confirmed_crit:
        verdict = "BLOCK"
        reasons.append(f"{len(confirmed_crit)} critical issue(s) confirmed by 2+ independent scanners")
    if len(flaggers) >= 3:
        verdict = "BLOCK"
        reasons.append(f"{len(flaggers)} of {len(sec_runs)} security scanners report high/critical issues")
    if verdict != "BLOCK":
        if len(flaggers) == 2:
            verdict = "REVIEW"
            reasons.append(f"2 of {len(sec_runs)} security scanners report high/critical issues: {', '.join(flaggers)}")
        if dni:
            verdict = "REVIEW"
            reasons.append(f"{', '.join(dni)} says do not install (single scanner - check its findings)")
        if single_crit:
            verdict = "REVIEW"
            reasons.append(f"{len(single_crit)} critical issue(s) reported by only one scanner - possible false positive")
    if verdict != "BLOCK":
        highs = [c for c in clusters if c["severity"] == "high"]
        if highs:
            verdict = "REVIEW"
            reasons.append(f"{len(highs)} high-severity issue(s) to check")
        elif flaggers and verdict == "PASS":   # filed under a non-security category, so in no cluster
            verdict = "REVIEW"
            reasons.append(f"{', '.join(flaggers)} reports high-severity issues (single scanner - check its findings)")
        if security_score is not None and security_score < 70 and verdict == "PASS":
            verdict = "REVIEW"
            reasons.append(f"Security score {security_score}")
        if quality_score is not None and quality_score < 60:
            verdict = "REVIEW" if verdict == "PASS" else verdict
            reasons.append(f"Quality score {quality_score} is low")
        if dedup_pen:
            reasons.append(f"{dedup_pen} overlap/duplication note(s)")
    if len(sec_runs) < 2:
        reasons.append(f"Only {len(sec_runs)} security scanner(s) ran - install more for a reliable verdict")
        if verdict == "PASS":
            verdict = "INCOMPLETE"
    checked = sum(1 for r in ok_runs for f in r.findings if f.checked)
    if checked:
        reasons.append(f"{checked} warning{'s' if checked > 1 else ''} you checked and marked as not a problem "
                       f"{'are' if checked > 1 else 'is'} not counted")
    looked = sum(1 for r in ok_runs for f in r.findings if f.cleared and not f.checked)
    if looked:
        reasons.append(f"{looked} warning{'s' if looked > 1 else ''} the second look found to be "
                       f"{'false alarms are' if looked > 1 else 'a false alarm is'} not counted")
    if verdict == "PASS" and not reasons:
        reasons.append(f"All {len(sec_runs)} security scanners clean; no blocking quality issues")

    result.verdict = verdict
    result.verdict_reasons = reasons
    result.scores = {
        "security": security_score,
        "quality": quality_score,
        "efficiency": efficiency_score,
        "reputation": rep_score,
        "live": live_score,
        "security_tools_ran": len(sec_runs),
        "security_tools_flagging": len(flaggers),
        "flagging_tools": flaggers,
        "clusters": clusters,
        "category_matrix": category_matrix(result),
        "total_findings": sum(len(r.findings) for r in ok_runs),
        "checked_findings": checked,
        "looked_findings": looked,
        "verdict_without_marks": _without_marks(result) if checked or looked else verdict,
    }
