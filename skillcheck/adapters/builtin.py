"""skillcheck's own checks. They need nothing installed, so every run has at
least a baseline even on a fresh machine."""
from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import urlparse

from ..models import Finding, Skill, ToolRun
from .base import Adapter, Context

TEXT_EXT = {".md", ".txt", ".py", ".sh", ".ps1", ".js", ".ts", ".mjs", ".cjs", ".json", ".yaml", ".yml", ".toml",
            ".rb", ".go", ".rs", ".bat", ".cmd", ".psm1", ".html", ".css", ".xml", ".ini", ".cfg", ".sql", ""}
BINARY_EXT = {".exe", ".dll", ".so", ".dylib", ".bin", ".pyc", ".jar", ".class", ".wasm", ".msi", ".app", ".deb"}
SCRIPT_EXT = {".py", ".sh", ".ps1", ".js", ".ts", ".mjs", ".cjs", ".rb", ".bat", ".cmd", ".psm1", ".go"}
HIDDEN_CHARS = re.compile("[​‌‍⁠﻿‪-‮⁦-⁩\U000e0000-\U000e007f]")
URL_RE = re.compile(r"https?://[^\s'\"<>)\]`]+")
LINK_RE = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")
NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
TRIGGER_RE = re.compile(r"\b(use (?:this )?(?:skill )?(?:when|for|whenever|if)|trigger|when the user|invoke when)\b",
                        re.I)
BENIGN_DOMAINS = {"example.com", "example.org", "localhost", "127.0.0.1", "github.com", "docs.anthropic.com",
                  "docs.claude.com", "agentskills.io", "en.wikipedia.org", "learn.microsoft.com", "pypi.org",
                  "www.npmjs.com", "npmjs.com", "conventionalcommits.org", "www.conventionalcommits.org"}


def est_tokens(text: str) -> int:
    return max(0, round(len(text) / 4))


def read_text(p: Path, limit: int = 2_000_000) -> str:
    try:
        if p.stat().st_size > limit:
            return ""
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


class BuiltinStructure(Adapter):
    id = "builtin-structure"
    display = "skillcheck structure & quality"
    kind = "quality"
    description = "Spec compliance, description/trigger quality, token budget, broken links, examples, orphans."

    def run(self, skill: Skill, ctx: Context) -> ToolRun:
        r = self.new_run()
        fm, body, root = skill.frontmatter, skill.body, Path(skill.path)
        add = r.findings.append
        score = 100.0

        def hit(points: float, sev: str, title: str, cat: str, msg: str = "", rem: str = "", file: str = "SKILL.md"):
            nonlocal score
            score -= points
            add(Finding(tool=self.id, severity=sev, title=title, category=cat, message=msg, remediation=rem,
                        file=file, rule=title.lower().replace(" ", "-")[:40]))

        name = str(fm.get("name") or "")
        desc = str(fm.get("description") or "").strip()
        if not fm:
            hit(30, "high", "Missing YAML frontmatter", "structure", "SKILL.md has no frontmatter block.",
                "Start SKILL.md with ---, name:, description:, ---")
        if not name:
            hit(15, "high", "Missing name", "structure", rem="Add a lowercase, hyphenated name: field.")
        else:
            if not NAME_RE.match(name) or len(name) > 64:
                hit(5, "low", "Name not in spec format", "structure",
                    f"'{name}' should be lowercase letters, digits and single hyphens, max 64 chars.")
            if name != Path(skill.path).name:
                hit(2, "info", "Name differs from folder", "structure",
                    f"name '{name}' vs folder '{Path(skill.path).name}'. Some agents key on the folder.")
        if not desc:
            hit(30, "high", "Missing description", "discoverability",
                "Without a description the agent cannot decide when to load the skill.",
                "Add a description saying what the skill does and when to use it.")
        else:
            if len(desc) > 1024:
                hit(10, "medium", "Description over 1024 characters", "discoverability",
                    f"{len(desc)} chars; the spec limit is 1024 and long descriptions cost tokens in every session.")
            if len(desc) < 50:
                hit(12, "medium", "Description too short to trigger reliably", "discoverability",
                    f"Only {len(desc)} chars.", "Say what it does and when to use it, with the words users say.")
            m = TRIGGER_RE.search(desc)
            if not m:
                hit(10, "medium", "Description has no 'when to use' trigger", "discoverability",
                    "Agents pick skills from the description; state the situations that should trigger it.",
                    "Add a sentence like 'Use when the user asks to ...'.")
            elif m.start() > 200:
                hit(3, "low", "Trigger phrase buried late in description", "discoverability",
                    f"Trigger starts at character {m.start()}; some harnesses truncate descriptions.")
        if not fm.get("license"):
            hit(1, "info", "No license declared", "license", rem="Add license: (e.g. MIT) so reuse terms are clear.")

        body_tokens = est_tokens(body)
        body_lines = body.count("\n") + 1 if body else 0
        if not body.strip():
            hit(25, "high", "Empty instructions", "content", "SKILL.md has no body.")
        elif body_tokens > 5000:
            hit(12, "medium", "SKILL.md body is very long", "efficiency",
                f"~{body_tokens} tokens load whenever the skill triggers.",
                "Move detail into references/ files and link to them (progressive disclosure).")
        elif body_lines > 500:
            hit(5, "low", "SKILL.md over 500 lines", "efficiency", f"{body_lines} lines.")
        if body.strip() and not re.search(r"```|^\s*(#+\s*)?examples?\b|e\.g\.|for example", body, re.I | re.M):
            hit(8, "low", "No examples", "content",
                "Skills without a worked example are harder for the agent to apply.",
                "Add one input -> output example.")

        # broken relative links
        for target in sorted(set(LINK_RE.findall(body))):
            if re.match(r"^[a-z]+:", target) or target.startswith("/"):
                continue
            if not (root / target).exists():
                hit(4, "medium", "Broken link", "structure", f"Linked file '{target}' does not exist.")
        # orphan bundled files
        text_all = body + " ".join(read_text(root / f) for f in skill.files if f.endswith(".md"))
        for f in skill.files:
            if f.startswith(("scripts/", "references/", "assets/")) and Path(f).name not in text_all and f not in text_all:
                hit(1, "info", "Unreferenced bundled file", "structure", f"{f} is never mentioned.", file=f)

        r.score = max(0.0, round(score, 1))
        r.metrics = {
            "description_chars": len(desc),
            "body_tokens_est": body_tokens,
            "metadata_tokens_est": est_tokens(name + desc),
            "body_lines": body_lines,
            "file_count": len(skill.files),
            "script_count": sum(1 for f in skill.files if Path(f).suffix.lower() in SCRIPT_EXT),
            "reference_count": sum(1 for f in skill.files if f.startswith("references/")),
            "has_examples": not any(f.title == "No examples" for f in r.findings),
        }
        r.verdict = "pass" if r.score >= 70 else "needs work"
        return r


class BuiltinHygiene(Adapter):
    id = "builtin-hygiene"
    display = "skillcheck file hygiene"
    kind = "security"
    description = "Hidden Unicode, symlink escapes, bundled binaries, network egress map, large files."

    def run(self, skill: Skill, ctx: Context) -> ToolRun:
        r = self.new_run()
        root = Path(skill.path).resolve()
        domains: dict[str, int] = {}
        for rel in skill.files:
            p = root / rel
            if p.is_symlink():
                try:
                    tgt = p.resolve()
                    if root not in tgt.parents and tgt != root:
                        r.findings.append(Finding(self.id, "high", "Symlink points outside the skill", "privilege",
                                                  rule="symlink-escape", file=rel,
                                                  message=f"{rel} -> {os.readlink(p)}"))
                except OSError:
                    pass
            ext = p.suffix.lower()
            if ext in BINARY_EXT:
                r.findings.append(Finding(self.id, "medium", "Bundled binary file", "supply_chain", rule="binary",
                                          file=rel, message="Binaries cannot be reviewed by reading them.",
                                          remediation="Prefer source scripts; verify where this binary came from."))
                continue
            try:
                size = p.stat().st_size
            except OSError:
                continue
            if size > 1_000_000:
                r.findings.append(Finding(self.id, "low", "Large file", "efficiency", rule="large-file", file=rel,
                                          message=f"{size // 1024} KB"))
            if ext not in TEXT_EXT:
                continue
            text = read_text(p)
            for i, line in enumerate(text.splitlines(), 1):
                if HIDDEN_CHARS.search(line):
                    r.findings.append(Finding(self.id, "high", "Hidden Unicode characters", "obfuscation",
                                              rule="hidden-unicode", file=rel, line=i,
                                              message="Zero-width or bidirectional control characters can hide "
                                                      "instructions from human reviewers.",
                                              evidence=repr(line[:120])))
                    break
            for u in URL_RE.findall(text):
                host = (urlparse(u).hostname or "").lower()
                if host:
                    domains[host] = domains.get(host, 0) + 1
        unusual = sorted(d for d in domains if d not in BENIGN_DOMAINS and not d.endswith((".example", ".invalid",
                                                                                            ".test")))
        if unusual:
            r.findings.append(Finding(self.id, "info", f"Contacts {len(unusual)} external domain(s)", "network",
                                      rule="egress-map", message=", ".join(unusual[:12]),
                                      remediation="Check each domain is expected for what the skill claims to do."))
        r.metrics = {"domains": domains, "unusual_domains": unusual}
        r.verdict = "flagged" if r.flagged else "clean"
        return r
