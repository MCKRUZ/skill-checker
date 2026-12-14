"""Locked-down arguments for running the `claude` CLI on untrusted skill text.

The settings go in files, not inline JSON: an npm install of Claude Code puts `claude.cmd` on PATH, and cmd.exe
acts on the quotes in JSON, so the runner refuses to hand them to a batch file.
"""
from __future__ import annotations

import json
from pathlib import Path


def locked_args(folder: Path) -> list[str]:
    """No user, project or local settings, hooks, plugins or MCP servers. The two config files are written to
    `folder`, which must stay in place while claude runs."""
    settings = folder / "settings.json"
    settings.write_text(json.dumps({"disableAllHooks": True}), encoding="utf-8")
    mcp = folder / "mcp.json"
    mcp.write_text(json.dumps({"mcpServers": {}}), encoding="utf-8")
    return ["--setting-sources", "", "--settings", str(settings), "--strict-mcp-config", "--mcp-config", str(mcp)]
