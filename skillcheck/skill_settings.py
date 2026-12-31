"""The frontmatter fields Claude Code itself acts on, and whether two versions of a skill set them the same way.

The open Agent Skills spec lists few of these, so its checkers call the others unexpected. Claude Code reads them only
at the top level: moved under `metadata`, `user-invocable: false` no longer hides a skill from the / menu.
Field names: https://code.claude.com/docs/en/skills (frontmatter reference)."""
from __future__ import annotations

import re

SETTINGS = {"allowed-tools", "disallowed-tools", "argument-hint", "arguments", "disable-model-invocation",
            "user-invocable", "model", "effort", "context", "agent", "background", "hooks", "paths", "shell"}
# Words Claude reads rather than settings it obeys, but just as unknown to the spec.
KNOWN = SETTINGS | {"when_to_use"}
_TOOL = re.compile(r"[^\s,(]+(?:\([^)]*\))?")


def _same_form(key: str, value: object) -> object:
    """A value without the ways of writing it that mean the same: tools as a list or as one line."""
    if key in ("allowed-tools", "disallowed-tools"):
        items = value if isinstance(value, list) else [value or ""]
        return sorted(t for item in items for t in _TOOL.findall(str(item)))
    return value if isinstance(value, (dict, list)) else str(value).strip().lower()


def changed(before: dict, after: dict) -> list[str]:
    """The settings that were dropped, added or given another value, by name."""
    return sorted(k for k in SETTINGS if (k in before) != (k in after)
                  or (k in before and _same_form(k, before[k]) != _same_form(k, after[k])))
