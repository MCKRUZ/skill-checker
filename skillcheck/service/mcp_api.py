"""The engine's tool (MCP) server requests: the Tool servers page's list, and switches with preview, apply and
undo. Nothing here starts a server. Env and header values never leave the engine, and secrets spotted in a command
line or address are masked before anything is sent."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from .. import mcp_risks, mcp_servers
from .jobs import Jobs
from .mcp_switch import ACTIONS, EVERYWHERE, McpSwitch
from .protocol import ApiError
from .store import Store
from .switch_log import MINE, SwitchLog


def _need(p: dict, key: str) -> str:
    value = p.get(key)
    if not isinstance(value, str) or not value:
        raise ApiError(f"Missing {key}")
    return value


def _action(p: dict) -> tuple[str, str, str]:
    action = _need(p, "action")
    if action not in ACTIONS:
        raise ApiError("action must be on, off, approve or reject")
    return _need(p, "key"), action, _need(p, "scope")


class McpApi:
    def __init__(self, store: Store, jobs: Jobs, log: SwitchLog, user_home: Path) -> None:
        self.store = store
        self.jobs = jobs
        self.home = user_home
        self.switch = McpSwitch(log, user_home)

    def handlers(self) -> dict[str, Callable[[dict], Any]]:
        return {
            "servers.list": lambda p: self.list(),
            "servers.preview": lambda p: self.switch.preview(*_action(p)),
            "servers.apply": self.apply,
        }

    def list(self) -> dict:
        inv = mcp_servers.inventory(self.home)
        servers = []
        for s in inv.servers:
            states = {str(p): st for p in inv.projects if (st := inv.state(s, p)) is not None}
            servers.append({**mcp_risks.masked(s.public()), "states": states, "notes": mcp_risks.notes(s),
                            "changes": self.changes(s.name)})
        return {"servers": servers, "projects": [{"path": str(p), "name": p.name} for p in inv.projects],
                "everywhere": EVERYWHERE}

    def changes(self, name: str) -> list[dict]:
        """This app's server switches for the name, newest first; a batch's rows share `batch`."""
        return self.store.all("SELECT * FROM switch_changes WHERE section LIKE 'mcp.%' AND name = ? AND source = ? "
                              "ORDER BY at DESC, rowid DESC", name, MINE)

    def apply(self, p: dict) -> dict:
        key, action, scope = _action(p)
        name = key.rsplit("|", 1)[-1]
        where = "everywhere" if scope == EVERYWHERE else f"in {Path(scope).name}"

        def work(job):
            done = self.switch.apply(job, key, action, scope)
            job.emit("servers.changed", {"key": key})
            return done

        return self.jobs.start("switch", f"{action.capitalize()} {name} {where}", key, work).view()
