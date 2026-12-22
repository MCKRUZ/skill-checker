"""Slips in a hook's settings that keep it from doing its job, found from the settings alone (free, nothing is run).

- A matcher written like a permission rule, such as `Write(*.cs)`. Claude Code compares a matcher with the tool's
  name only (an exact name, a list of names, or a JavaScript regular expression), so it never matches and the hook
  never runs. That kind of rule belongs in the hook's `if` field.
- A variable Claude Code never sets, such as `$CLAUDE_FILE_PATH`: it is always empty. The edited file's path comes
  in the JSON the hook reads from its input, under `tool_input.file_path`.
- A timeout written in milliseconds. Claude Code counts `timeout` in seconds.

Source for the matcher rules and the variables Claude Code does set: https://code.claude.com/docs/en/hooks
(checked 2026-12-21).
"""
from __future__ import annotations

import re

from . import hook_risks

TOOL_EVENTS = ("PreToolUse", "PostToolUse", "PostToolUseFailure", "PermissionRequest")
DOCUMENTED_VARIABLES = ("CLAUDE_PROJECT_DIR", "CLAUDE_PLUGIN_ROOT", "CLAUDE_PLUGIN_DATA", "CLAUDE_ENV_FILE",
                        "CLAUDE_CODE_REMOTE")
UNSET_VARIABLES = ("CLAUDE_FILE_PATHS", "CLAUDE_FILE_PATH", "CLAUDE_TOOL_INPUT", "CLAUDE_TOOL_NAME",
                   "CLAUDE_TOOL_OUTPUT")
MS_FROM = 1000

_RULE = re.compile(r"^\s*([A-Za-z][\w-]*)\(([^|()]*)\)\s*$")
_GLOB_OR_WORDS = re.compile(r"[*\s/:.]")
_UNSET = re.compile(r"(?:\$\{|\$env:|\$|%)(" + "|".join(UNSET_VARIABLES) + r")(?![\w])")


def slips(event: str, matcher: str, hook: dict) -> list[dict]:
    """[{code, text}] in the order: matcher, variable, timeout."""
    out = []
    rule = matcher_rule(event, matcher)
    if rule:
        out.append({"code": "matcher_rule",
                    "text": f"Its matcher {matcher.strip()} is written like a permission rule. Claude Code compares "
                            f"a matcher with the tool's name only, so this one never matches and the hook never "
                            f"runs."})
    variable = unset_variable(hook)
    if variable:
        out.append({"code": "unset_variable",
                    "text": f"It uses {variable}, which Claude Code never sets, so it's always empty. The file's "
                            f"path comes in the JSON the hook reads from its input, under tool_input.file_path."})
    timeout = ms_timeout(hook)
    if timeout:
        out.append({"code": "ms_timeout",
                    "text": f"Its timeout is {timeout}. Claude Code counts it in seconds, so that's {_long(timeout)}; "
                            f"it was most likely meant as {meant_seconds(timeout)} seconds."})
    return out


def matcher_rule(event: str, matcher: str) -> tuple[str, str] | None:
    """(tool name, the whole rule) when the matcher is a permission rule on a tool event."""
    if event not in TOOL_EVENTS:
        return None
    m = _RULE.match(matcher or "")
    if not m or not _GLOB_OR_WORDS.search(m.group(2)):
        return None
    return m.group(1), matcher.strip()


def unset_variable(hook: dict) -> str | None:
    """The first variable Claude Code never sets that a command hook uses, as it's named (no `$`)."""
    if str(hook.get("type", "command")) != "command":
        return None
    m = _UNSET.search(hook_risks.command_line(hook))
    return m.group(1) if m else None


def ms_timeout(hook: dict) -> int | None:
    t = hook.get("timeout")
    return t if isinstance(t, int) and not isinstance(t, bool) and t >= MS_FROM else None


def meant_seconds(timeout: int) -> int:
    return max(1, int(timeout / 1000 + 0.5))


def _long(seconds: int) -> str:
    if seconds >= 2 * 86400:
        return f"about {seconds // 86400} days"
    if seconds >= 2 * 3600:
        return f"about {seconds // 3600} hours"
    return f"about {seconds // 60} minutes"
