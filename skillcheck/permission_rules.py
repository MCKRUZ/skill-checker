"""What the Permissions page says about one rule: a key written in it (masked, then), and allow rules so broad that
Claude never has to ask: any command, any file edit, any website, or commands that delete, force-push or run code
fetched from the internet.

A rule is `Tool` or `Tool(specifier)`, as in Claude Code's settings (code.claude.com/docs/en/permissions).
"""
from __future__ import annotations

import re

from .hook_risks import has_secret, masked
from .mcp_risks import PROBLEM, REVIEW

_RULE = re.compile(r"^\s*([A-Za-z_*][\w.\-*]*)\s*(?:\((.*)\))?\s*$", re.S)
_SERVER_GLOB = re.compile(r"^mcp__[^*]+?__")
EVERYTHING = {"", "*", ":*", "**", "/**", "//**", "~/**", "./**"}
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
_RISKY = re.compile(
    r"\brm\s+-[a-z]*r[a-z]*f|\brm\s+-[a-z]*f[a-z]*r|\bsudo\b|\bgit\s+push\b.*(--force|-f\b)|\bgit\s+reset\s+--hard"
    r"|\b(curl|wget|iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b.*\|\s*(sh|bash|iex|Invoke-Expression|pwsh)\b"
    r"|\bRemove-Item\b.*-Recurse|--dangerously",
    re.I,
)
LISTS = ("allow", "ask", "deny")


def parse(rule: str) -> tuple[str, str | None]:
    """The tool a rule names and its specifier (None for a bare tool); ('', None) when it isn't a rule."""
    m = _RULE.match(rule)
    return (m.group(1), m.group(2)) if m else ("", None)


def notes(kind: str, rule: str) -> list[dict]:
    """Notes on one rule in the allow, ask or deny list."""
    out = []
    if has_secret(rule):
        out.append({"level": PROBLEM, "code": "secret_in_rule",
                    "text": "A key or password is written in this rule, where anyone who reads the settings file "
                            "sees it."})
    tool, spec = parse(rule)
    if not tool:
        out.append({"level": PROBLEM, "code": "not_a_rule",
                    "text": "This isn't written as Tool or Tool(…), so Claude Code can't use it."})
        return out
    if tool.startswith("mcp__") and spec is not None:
        out.append({"level": PROBLEM, "code": "mcp_brackets",
                    "text": "Claude Code skips a tool-server rule written with brackets. Write mcp__server or "
                            "mcp__server__tool."})
        return out
    if kind != "allow":
        return out
    if "*" in tool and not _SERVER_GLOB.match(tool):
        out.append({"level": PROBLEM, "code": "skipped_glob",
                    "text": "Claude Code skips an allow rule with * unless it starts with mcp__server__, so this "
                            "one does nothing."})
        return out
    if tool in ("Agent", "Task") and spec and ":" in spec:
        out.append({"level": PROBLEM, "code": "deny_only",
                    "text": "A rule on an agent's settings, such as model:, works only in ask and deny, so this one "
                            "does nothing."})
        return out
    whole = spec is None or spec.strip() in EVERYTHING
    if tool in ("Bash", "PowerShell") and whole:
        out.append({"level": REVIEW, "code": "every_command",
                    "text": "Claude may run any command without asking."})
    elif tool in EDIT_TOOLS and whole:
        out.append({"level": REVIEW, "code": "every_edit",
                    "text": "Claude may change any file without asking."})
    elif tool == "WebFetch" and whole:
        out.append({"level": REVIEW, "code": "any_site",
                    "text": "Claude may read any website without asking."})
    elif tool in ("Bash", "PowerShell") and spec and _RISKY.search(spec):
        out.append({"level": REVIEW, "code": "risky_command",
                    "text": "It lets Claude run, without asking, a command that deletes, force-pushes or runs code "
                            "fetched from the internet."})
    return out


def shown(rule: str) -> str:
    """The rule as the page shows it: a key in it masked."""
    return masked(rule)
