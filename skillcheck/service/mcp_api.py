"""The engine's MCP server requests: the MCP servers page's list, switches with preview, apply and undo,
and Test connection. Only Test connection starts a server, as a job, and a project's server Matt hasn't approved
runs only after he has seen and confirmed the exact command. Env and header values never leave the engine, and
secrets spotted in a command line or address are masked before anything is sent, in error text too."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable, Mapping

from .. import claude_code, mcp_probe, mcp_risks, mcp_servers, switches
from .jobs import Jobs
from .mcp_switch import ACTIONS, EVERYWHERE, McpSwitch
from .protocol import ApiError
from .store import Store, now
from .switch_log import MINE, SwitchLog

VERBS = {"on": "Turn on", "off": "Turn off", "approve": "Approve", "reject": "Reject"}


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
            "servers.test": self.test,
        }

    def list(self) -> dict:
        inv = mcp_servers.inventory(self.home)
        servers = []
        for s in inv.servers:
            states = {str(p): st for p in inv.projects if (st := inv.state(s, p)) is not None}
            tested = self.store.one("SELECT * FROM server_tests WHERE id = ?", s.key)
            servers.append({**mcp_risks.masked(s.public()), "states": states, "notes": mcp_risks.notes(s),
                            "changes": self.changes(s.name), "test": tested and {**tested["result"], "at": tested["at"]}})
        return {"servers": servers, "projects": [{"path": str(p), "name": claude_code.project_label(p)} for p in inv.projects],
                "everywhere": EVERYWHERE}

    def changes(self, name: str) -> list[dict]:
        """This app's server switches for the name, newest first; a batch's rows share `batch`."""
        return self.store.all("SELECT * FROM switch_changes WHERE section LIKE 'mcp.%' AND name = ? AND source = ? "
                              "ORDER BY at DESC, rowid DESC", name, MINE)

    def apply(self, p: dict) -> dict:
        key, action, scope = _action(p)
        name = key.rsplit("|", 1)[-1]
        where = "everywhere" if scope == EVERYWHERE else f"in {claude_code.project_label(Path(scope))}"

        def work(job):
            done = self.switch.apply(job, key, action, scope)
            job.emit("servers.changed", {"key": key})
            return done

        return self.jobs.start("switch", f"{VERBS[action]} {name} {where}", key, work).view()

    # ------------------------------------------------------------------ test connection
    def test(self, p: dict) -> dict:
        """Start the server (or call it), list its tools, end it; the latest result is kept per server. Returns
        {needs_confirm, runs} instead, starting nothing, for a project's server not approved, until `confirmed`."""
        key = _need(p, "key")
        inv = mcp_servers.inventory(self.home)
        server = next((s for s in inv.servers if s.key == key), None)
        if server is None:
            raise ApiError("That MCP server isn't in Claude Code's config any more.")
        shown = mcp_risks.masked(server.public())
        runs = shown["url"] or " ".join([shown["command"] or "", *shown["args"]]).strip()
        unapproved = server.scope == "project" and server.project is not None and inv.state(
            server, server.project, ignore_off=True) in (mcp_servers.PENDING, mcp_servers.REJECTED)
        if unapproved and p.get("confirmed") is not True:
            return {"needs_confirm": True, "runs": runs,
                    "reason": f"{server.name} comes from {claude_code.project_label(server.project)}'s .mcp.json and isn't approved, so "  # type: ignore[union-attr]
                              "testing it runs code from that project that you haven't agreed to run."}

        def work(job):
            job.step(f"Starting {runs}" if server.transport == "stdio" else f"Calling {runs}")
            result = mcp_probe.probe(_plain(server.spec), cwd=str(server.project or self.home))
            record = _record(result, server, self._tool_search())
            self.store.delete("server_tests", key)
            self.store.insert("server_tests", {"id": key, "at": now(), "result": record})
            job.emit("servers.changed", {"key": key})
            return record

        return self.jobs.start("probe", f"Test {server.name}", key, work).view()

    def _tool_search(self) -> str | None:
        """ENABLE_TOOL_SEARCH as Claude Code sees it: the user settings' env first, then this process's."""
        try:
            env = switches.read(switches.user_file(self.home)).get("env")
        except switches.SettingsError:
            env = None
        value = env.get("ENABLE_TOOL_SEARCH") if isinstance(env, dict) else None
        return str(value) if value is not None else os.environ.get("ENABLE_TOOL_SEARCH")


def _plain(value: Any) -> Any:
    """The frozen config as plain dicts and lists, the shapes Claude Code stores."""
    if isinstance(value, Mapping):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, tuple):
        return [_plain(v) for v in value]
    return value


def _record(result: mcp_probe.ProbeResult, server: mcp_servers.Server, tool_search: str | None) -> dict:
    """What the page shows: estimates, not counts. `loaded` follows Claude Code's tool search rules for this server
    alone (with ENABLE_TOOL_SEARCH=auto the real choice also depends on every other server's tools)."""
    always = server.spec.get("alwaysLoad")
    return {"status": result.status, "latency_ms": result.latency_ms,
            "error": mcp_risks.scrub(result.error, server.public()),
            "server_name": result.server_name, "server_version": result.server_version,
            "protocol_version": result.protocol_version,
            "tools": [{"name": t.name, "description": t.description[:300]} for t in result.tools],
            "at_start": result.at_start, "all_tools": result.all_tools,
            "loaded": mcp_probe.tokens_loaded(result, tool_search, always if isinstance(always, bool) else None)}
