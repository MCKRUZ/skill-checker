"""Running the `claude` CLI: locked-down arguments for untrusted skill text, and why a run failed.

The settings go in files, not inline JSON: an npm install of Claude Code puts `claude.cmd` on PATH, and cmd.exe
acts on the quotes in JSON, so the runner refuses to hand them to a batch file.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

# Printed on stderr when the model is newer than the installed claude, on runs that work too. It is never the reason.
_WARNING = re.compile(r"^\[claude-code:unrecognized_model\].*$\n?", re.M)


def without_warnings(stderr: str) -> str:
    return _WARNING.sub("", stderr)


def failure_reason(stdout: str) -> str:
    """Why a `claude -p --output-format json` run failed, from its own reply; "" when stdout isn't such a reply."""
    try:
        data = json.loads(stdout)
    except ValueError:
        return ""
    if not isinstance(data, dict) or data.get("type") != "result" or data.get("is_error") is not True:
        return ""
    errors, result = data.get("errors"), data.get("result")
    said = [e for e in errors if isinstance(e, str)] if isinstance(errors, list) else []
    text = result.strip() if isinstance(result, str) else ""
    return "\n".join(said).strip() or text or str(data.get("subtype", ""))


def locked_args(folder: Path) -> list[str]:
    """No user, project or local settings, hooks, plugins or MCP servers. The two config files are written to
    `folder`, which must stay in place while claude runs."""
    settings = folder / "settings.json"
    settings.write_text(json.dumps({"disableAllHooks": True}), encoding="utf-8")
    mcp = folder / "mcp.json"
    mcp.write_text(json.dumps({"mcpServers": {}}), encoding="utf-8")
    return ["--setting-sources", "", "--settings", str(settings), "--strict-mcp-config", "--mcp-config", str(mcp)]
