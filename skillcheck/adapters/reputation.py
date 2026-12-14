"""Registry & provenance signals: GitHub repo health, skills.sh audits, Tessl link-out."""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from ..models import Finding, Skill, ToolRun
from ..runner import NO_WINDOW
from .base import Adapter, Context

VENDOR_OWNERS = {"anthropics", "microsoft", "azure", "azure-samples", "github", "vercel-labs", "vercel", "nvidia",
                 "google", "google-gemini", "openai", "aws-samples", "awslabs", "aws", "cloudflare", "stripe",
                 "huggingface", "langchain-ai", "mongodb", "supabase", "hashicorp", "docker", "figma", "atlassian",
                 "datadog", "snyk", "elastic", "redis", "neondatabase", "getsentry", "firecrawl", "get-convex"}
_cache: dict[str, object] = {}
_lock = threading.Lock()


def _get(url: str, headers: dict | None = None, timeout: int = 20) -> tuple[int, object | None]:
    req = urllib.request.Request(url, headers={"User-Agent": "skillcheck", "Accept": "application/json",
                                               **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, None
    except Exception:  # noqa: BLE001
        return 0, None


def github_source(skill: Skill) -> dict | None:
    """owner/repo/path for a skill: from the fetch metadata, or from a local clone's origin remote."""
    src = skill.source or {}
    if src.get("type") == "github":
        return {"owner": src["owner"], "repo": src["repo"], "path": src.get("path", ""), "sha": src.get("sha", "")}
    try:
        top = subprocess.run(["git", "-C", skill.path, "rev-parse", "--show-toplevel"], capture_output=True,
                             text=True, timeout=10, creationflags=NO_WINDOW)
        if top.returncode != 0:
            return None
        url = subprocess.run(["git", "-C", skill.path, "remote", "get-url", "origin"], capture_output=True,
                             text=True, timeout=10, creationflags=NO_WINDOW).stdout.strip()
        m = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?$", url)
        if not m:
            return None
        sha = subprocess.run(["git", "-C", skill.path, "rev-parse", "HEAD"], capture_output=True, text=True,
                             timeout=10, creationflags=NO_WINDOW).stdout.strip()
        rel = Path(skill.path).resolve().relative_to(Path(top.stdout.strip()).resolve()).as_posix()
        return {"owner": m.group(1), "repo": m.group(2), "path": "" if rel == "." else rel, "sha": sha}
    except Exception:  # noqa: BLE001
        return None


_gh_tok: list[str | None] = []


def _gh_cli_token() -> str | None:
    """Reuse the GitHub CLI's login when no token is in the environment (avoids the 60/hour anonymous limit)."""
    if not _gh_tok:
        tok = None
        try:
            from ..runner import which
            gh = which("gh")
            if gh:
                p = subprocess.run([gh, "auth", "token"], capture_output=True, text=True, timeout=10,
                                   creationflags=NO_WINDOW)
                tok = p.stdout.strip() or None if p.returncode == 0 else None
        except Exception:  # noqa: BLE001
            tok = None
        _gh_tok.append(tok)
    return _gh_tok[0]


def _days_since(iso: str | None) -> int | None:
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return (datetime.now(timezone.utc) - dt).days
    except ValueError:
        return None


class GitHubReputation(Adapter):
    id = "github"
    display = "GitHub repository health"
    kind = "reputation"
    description = "Stars, recency, licence, archived status, vendor-official owner, last change to this skill."

    def available(self, ctx: Context) -> tuple[bool, str]:
        return True, ""

    def run(self, skill: Skill, ctx: Context) -> ToolRun:
        r = self.new_run()
        gh = github_source(skill)
        if not gh:
            r.status, r.reason = "skipped", "Local skill with no GitHub origin"
            return r
        owner, repo = gh["owner"], gh["repo"]
        headers = {}
        tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or _gh_cli_token()
        if tok:
            headers["Authorization"] = f"Bearer {tok}"
        key = f"{owner}/{repo}"
        with _lock:
            cached = _cache.get(key)
        if cached is None:
            code, data = _get(f"https://api.github.com/repos/{owner}/{repo}", headers)
            if code != 200 or not isinstance(data, dict):
                r.status = "error"
                r.reason = ("GitHub API rate limit hit; set GITHUB_TOKEN" if code in (403, 429)
                            else f"GitHub API returned {code or 'no response'}")
                return r
            with _lock:
                _cache[key] = data
            cached = data
        d: dict = cached  # type: ignore[assignment]
        last_change = None
        if gh.get("path"):
            code, commits = _get(f"https://api.github.com/repos/{owner}/{repo}/commits?path={gh['path']}&per_page=1",
                                 headers)
            if code == 200 and isinstance(commits, list) and commits:
                last_change = commits[0].get("commit", {}).get("committer", {}).get("date")
        stars = int(d.get("stargazers_count") or 0)
        pushed_days = _days_since(d.get("pushed_at"))
        skill_days = _days_since(last_change) if last_change else pushed_days
        created_days = _days_since(d.get("created_at"))
        lic = (d.get("license") or {}).get("spdx_id") or ""
        org = (d.get("owner") or {}).get("type") == "Organization"
        vendor = owner.lower() in VENDOR_OWNERS
        score = min(40.0, 10 * math.log10(stars + 1))           # 10k stars -> 40
        if skill_days is not None:
            score += 30 if skill_days <= 90 else 20 if skill_days <= 365 else 5
        score += 10 if lic and lic != "NOASSERTION" else 0
        score += 0 if d.get("archived") else 10
        score += 10 if vendor else 5 if org else 0
        r.score = round(min(100.0, score), 1)
        add = r.findings.append
        if d.get("archived"):
            add(Finding(self.id, "medium", "Repository is archived", "reputation", rule="archived",
                        message="No further fixes will land upstream."))
        if not lic or lic == "NOASSERTION":
            add(Finding(self.id, "low", "No recognisable licence on the repository", "license", rule="no-license",
                        message="Without a licence you have no clear right to reuse or adapt it."))
        if skill_days is not None and skill_days > 365:
            add(Finding(self.id, "low", f"Not updated in {skill_days} days", "reputation", rule="stale"))
        if created_days is not None and created_days < 30 and stars < 50:
            add(Finding(self.id, "low", "Brand-new repository with little traction", "reputation", rule="young",
                        message=f"Created {created_days} days ago, {stars} stars. Typosquats and malicious "
                                f"skills are often new."))
        if d.get("fork"):
            add(Finding(self.id, "info", "Repository is a fork", "reputation", rule="fork",
                        message="Check whether the upstream is the better-maintained source."))
        if vendor:
            add(Finding(self.id, "info", "Vendor-official publisher", "reputation", rule="vendor",
                        message=f"{owner} is a known vendor organisation."))
        r.verdict = "vendor" if vendor else ("established" if r.score >= 60 else "unproven")
        r.metrics = {"repo": key, "stars": stars, "forks": d.get("forks_count"), "open_issues": d.get("open_issues_count"),
                     "license": lic, "archived": d.get("archived"), "owner_type": (d.get("owner") or {}).get("type"),
                     "days_since_push": pushed_days, "days_since_skill_change": skill_days,
                     "repo_age_days": created_days, "commit": gh.get("sha", "")[:12], "path": gh.get("path", "")}
        base = f"https://github.com/{key}"
        r.links = {"GitHub": base + (f"/tree/{gh.get('sha') or 'HEAD'}/{gh['path']}" if gh.get("path") else ""),
                   "Tessl registry": f"https://tessl.io/registry/skills/github/{key}/{skill.name}",
                   "skills.sh": f"https://skills.sh/{key}/{skill.name}"}
        return r


class SkillsShAudit(Adapter):
    id = "skills-sh"
    display = "skills.sh audits & installs"
    kind = "reputation"
    homepage = "https://skills.sh/docs/api"
    description = "Install count plus third-party audits (Gen Agent Trust Hub, Socket, Snyk, Runlayer, ZeroLeaks)."

    def available(self, ctx: Context) -> tuple[bool, str]:
        return True, ""

    def run(self, skill: Skill, ctx: Context) -> ToolRun:
        r = self.new_run()
        gh = github_source(skill)
        if not gh:
            r.status, r.reason = "skipped", "Only GitHub-hosted skills are listed on skills.sh"
            return r
        source = f"{gh['owner']}/{gh['repo']}"
        headers = {}
        if os.environ.get("SKILLS_SH_TOKEN"):
            headers["Authorization"] = f"Bearer {os.environ['SKILLS_SH_TOKEN']}"
        r.links = {"skills.sh": f"https://skills.sh/{source}/{skill.name}"}
        code, data = _get(f"https://skills.sh/api/v1/skills/audit/{source}/{skill.name}", headers)
        if code in (401, 403):
            r.status, r.reason = "skipped", "skills.sh API needs SKILLS_SH_TOKEN (a Vercel OIDC token)"
            return r
        if code == 404:
            r.status, r.reason = "skipped", "Not listed or not yet audited on skills.sh"
            return r
        if code != 200 or not isinstance(data, dict):
            r.status, r.reason = "error", f"skills.sh returned {code or 'no response'}"
            return r
        sev = {"NONE": "info", "LOW": "low", "MEDIUM": "medium", "HIGH": "high", "CRITICAL": "critical"}
        fails = 0
        for a in data.get("audits", []):
            status = str(a.get("status", "")).lower()
            fails += status == "fail"
            level = sev.get(str(a.get("riskLevel", "")).upper()) or {"fail": "high", "warn": "medium"}.get(status, "info")
            r.findings.append(Finding(self.id, level, f"{a.get('provider')}: {status or 'n/a'}", "reputation",
                                      rule=str(a.get("provider", "")), message=str(a.get("summary") or "")[:400]))
        code2, detail = _get(f"https://skills.sh/api/v1/skills/{source}/{skill.name}", headers)
        installs = detail.get("installs") if isinstance(detail, dict) else None
        warns = sum(1 for a in data.get("audits", []) if str(a.get("status", "")).lower() == "warn")
        r.score = float(max(0, 100 - 35 * fails - 10 * warns))
        r.metrics = {"installs": installs, "audits": len(data.get("audits", [])), "failed_audits": fails,
                     "warned_audits": warns}
        r.verdict = "fail" if fails else "pass"
        return r
