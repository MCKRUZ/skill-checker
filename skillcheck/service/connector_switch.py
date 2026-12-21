"""claude.ai connectors on or off for Claude Code on this computer.

A connector (Gmail, Notion, ...) belongs to your claude.ai account, so it can't be removed here. Claude Code can be
told not to start one: an entry {"serverName": "claude.ai <name>"} in deniedMcpServers in ~/.claude/settings.json.
Turning it on takes that entry out again. The connector stays in your account and in claude.ai itself; only Claude
Code sessions on this computer stop loading it. Every change goes through the switch log, so it has a backup and Undo.
"""
from __future__ import annotations

from pathlib import Path

from .. import switches
from ..claude_code import _read_json
from .protocol import ApiError
from .store import new_id
from .switch_log import SwitchLog

SECTION = "connector.off"
KEYS = ("deniedMcpServers",)
PREFIX = "claude.ai "
REOPEN = "Claude Code sessions that are already open keep their connectors; new sessions follow this."


class ConnectorSwitch:
    def __init__(self, log: SwitchLog, user_home: Path) -> None:
        self.log = log
        self.home = user_home

    def names(self) -> list[str]:
        """Every claude.ai connector Claude Code has connected on this computer, as Claude Code names it."""
        found = _read_json(self.home / ".claude.json").get("claudeAiMcpEverConnected")
        return sorted({n for n in found if isinstance(n, str) and n.startswith(PREFIX)}) if isinstance(found, list) else []

    def denied(self) -> set[str]:
        listed = switches.read(switches.user_file(self.home)).get(KEYS[0])
        if not isinstance(listed, list):
            return set()
        return {e["serverName"] for e in listed if isinstance(e, dict) and isinstance(e.get("serverName"), str)}

    def _check(self, name: str, action: str) -> bool:
        if action not in ("on", "off"):
            raise ApiError("action must be on or off")
        if name not in self.names() and name not in self.denied():
            raise ApiError("That isn't a claude.ai connector Claude Code knows on this computer.")
        off = name in self.denied()
        if off == (action == "off"):
            raise ApiError(f"{name} is already {action}.")
        return action == "off"

    def preview(self, name: str, action: str) -> dict:
        try:
            member = self._check(name, action)
        except ApiError as e:
            return {"name": name, "action": action, "allowed": False, "reason": str(e), "steps": [], "notes": []}
        return {"name": name, "action": action, "allowed": True, "reason": "",
                "steps": [self._text(name, member)],
                "notes": ["The connector stays in your claude.ai account; only Claude Code here stops loading it.",
                          REOPEN]}

    def apply(self, name: str, action: str) -> dict:
        member = self._check(name, action)
        batch = new_id("batch")
        done = self.log.set_members([{"section": SECTION, "name": name, "file": switches.user_file(self.home),
                                      "keys": KEYS, "project": None, "member": member,
                                      "texts": [self._text(name, member)]}], batch)
        return {"batch": batch, "changes": done}

    def _text(self, name: str, member: bool) -> str:
        file = switches.user_file(self.home)
        return (f"Add {name} to deniedMcpServers in {file}." if member
                else f"Take {name} out of deniedMcpServers in {file}.")
