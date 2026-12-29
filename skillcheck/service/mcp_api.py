"""The engine's MCP server requests: the MCP servers page's list, switches with preview, apply and undo,
and Test connection. Only Test connection starts a server, as a job, and a project's server Matt hasn't approved
runs only after he has seen and confirmed the exact command. Env and header values never leave the engine, and
secrets spotted in a command line or address are masked before anything is sent, in error text too.

Each server comes with what is known of what it does (mcp_about): Claude's summary and the server's own words from
its last test, its package's description, its plugin's. npm is asked in the background, never while listing, a
package at a time, at most once a week (a day after a failure), and never in offline mode. Claude sums up a tested
server only with Use LLM analysis on.

A project's copy still waiting for approval can be left that way on purpose. That is skillcheck's own note, not a
setting: Claude Code's files stay as they are, and the mark holds only while that copy is set up the same way."""
from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Mapping

from .. import claude_code, mcp_about, mcp_probe, mcp_risks, mcp_servers, plugin_details, switches
from .jobs import Job, Jobs
from .mcp_switch import ACTIONS, EVERYWHERE, McpSwitch
from .protocol import ApiError
from .settings import Settings
from .store import Store, now
from .switch_log import MINE, SwitchLog

VERBS = {"on": "Turn on", "off": "Turn off", "approve": "Approve", "reject": "Reject"}
NPM_FRESH = timedelta(days=7)
NPM_RETRY = timedelta(days=1)
TOOL_TEXT = 16_384   # the most of a tool's description Claude Code lets Claude read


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


def _version(s: mcp_servers.Server) -> str:
    """Changes when what the app shows of a server's set-up does. A hash, so no address or argument is stored."""
    return hashlib.sha256(json.dumps(s.public(), sort_keys=True).encode()).hexdigest()


class McpApi:
    def __init__(self, store: Store, jobs: Jobs, log: SwitchLog, user_home: Path, settings: Settings) -> None:
        self.store = store
        self.jobs = jobs
        self.home = user_home
        self.settings = settings
        self.switch = McpSwitch(log, user_home)
        self._looking = threading.Lock()      # held while npm is being asked, so one lookup runs at a time

    def handlers(self) -> dict[str, Callable[[dict], Any]]:
        return {
            "servers.list": lambda p: self.list(),
            "servers.preview": lambda p: self.switch.preview(*_action(p)),
            "servers.apply": self.apply,
            "servers.leave": self.leave,
            "servers.test": self.test,
        }

    def list(self) -> dict:
        inv = mcp_servers.inventory(self.home)
        npm = self._npm_descriptions(inv.servers)
        plugins = self._plugin_descriptions(inv.servers)
        left = {r["id"]: r["version"] for r in self.store.all("SELECT * FROM servers_left")}
        servers = []
        for s in inv.servers:
            states = {str(p): st for p in inv.projects if (st := inv.state(s, p)) is not None}
            tested = self.store.one("SELECT * FROM server_tests WHERE id = ?", s.key)
            test = tested and {**tested["result"], "at": tested["at"]}
            servers.append({**mcp_risks.masked(s.public()), "states": states, "notes": mcp_risks.notes(s),
                            "left": s.key in left and left[s.key] == _version(s),
                            "changes": self.changes(s.name), "test": test, "about": _about(s, test, npm, plugins)})
        return {"servers": servers, "projects": [{"path": str(p), "name": inv.label(p)} for p in inv.projects],
                "everywhere": EVERYWHERE, "summaries": bool(self.settings.get("llm"))}

    # ------------------------------------------------------------------ what each server does
    def _plugin_descriptions(self, servers: list[mcp_servers.Server]) -> dict[str, tuple[str, int]]:
        """Each plugin's description, and how many servers it brings (they all share that one description)."""
        names: dict[str, set[str]] = {}
        for s in servers:
            if s.scope == "plugin":
                names.setdefault(s.plugin, set()).add(s.name)
        return {p.id: (plugin_details.description(p, self.home), len(names[p.id]))
                for p in claude_code.plugins(self.home) if p.id in names}

    def _npm_descriptions(self, servers: list[mcp_servers.Server]) -> dict[str, str]:
        """npm's descriptions known now; packages never asked about, or asked too long ago, are looked up after."""
        wanted = {n for s in servers if (n := mcp_about.npm_package(_argv(s)))}
        if not wanted:
            return {}
        rows = {r["id"][4:]: r for r in self.store.all("SELECT * FROM package_info WHERE id LIKE 'npm:%'")}
        stale = sorted(n for n in wanted if n not in rows or _stale(rows[n]))
        if stale:
            self._look_up(stale)
        return {n: r["result"]["description"] for n, r in rows.items() if r["result"].get("description")}

    def _look_up(self, names: list[str]) -> None:
        if os.environ.get("SKILLCHECK_OFFLINE") == "1" or not self._looking.acquire(blocking=False):
            return

        def work(job: Job) -> dict:
            try:
                for name in names:
                    job.step(f"Asking npm about {name}")
                    try:
                        result = {"ok": True, "description": mcp_about.fetch_npm(name)}
                    except (OSError, ValueError) as e:
                        result = {"ok": False, "description": "", "error": str(e)[:200]}
                    self.store.delete("package_info", "npm:" + name)
                    self.store.insert("package_info", {"id": "npm:" + name, "at": now(), "result": result})
                job.emit("servers.changed", {})
                return {"packages": len(names)}
            finally:
                self._looking.release()

        count = f"{len(names)} MCP servers do" if len(names) > 1 else "an MCP server does"
        try:
            self.jobs.start("lookup", f"Ask npm what {count}", "servers.about", work)
        except BaseException:
            self._looking.release()
            raise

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

    def leave(self, p: dict) -> dict:
        """Stop asking about a project's copy that waits for approval, or ask again."""
        key, left = _need(p, "key"), p.get("left")
        if not isinstance(left, bool):
            raise ApiError("left must be true or false")
        if left:
            inv = mcp_servers.inventory(self.home)
            server = next((s for s in inv.servers if s.key == key), None)
            if server is None or not any(inv.state(server, q) == mcp_servers.PENDING for q in inv.projects):
                raise ApiError("That MCP server isn't waiting for your approval any more.")
        with self.store.transaction() as db:
            db.execute("DELETE FROM servers_left WHERE id = ?", (key,))
            if left:
                db.execute("INSERT INTO servers_left (id, version, at) VALUES (?, ?, ?)",
                           (key, _version(server), now()))
        return {"key": key, "left": left}

    # ------------------------------------------------------------------ test connection
    def test(self, p: dict) -> dict:
        """Start the server (or call it), list its tools, end it; the latest result is kept per server. Returns
        {needs_confirm, runs} instead, starting nothing, for a project's server not approved, until `confirmed`."""
        key = _need(p, "key")
        model = self.settings.model("mcp_summary", p.get("model"))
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
                    "reason": f"{server.name} comes from {inv.label(server.project)}'s .mcp.json and isn't approved, so "  # type: ignore[union-attr]
                              "testing it runs code from that project that you haven't agreed to run."}

        def work(job):
            job.step(f"Starting {runs}" if server.transport == "stdio" else f"Calling {runs}")
            result = mcp_probe.probe(_plain(server.spec), cwd=str(server.project or self.home))
            record = _record(result, server, self._tool_search())
            if result.status == mcp_probe.OK and self.settings.get("llm"):
                record.update(_summary(job, server, result, model))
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


def _argv(server: mcp_servers.Server) -> list[str]:
    return mcp_about.real_argv(server.spec.get("command"), server.spec.get("args") or ())


def _stale(row: dict) -> bool:
    age = datetime.now().astimezone() - datetime.fromisoformat(row["at"])
    return age > (NPM_FRESH if row["result"].get("ok") else NPM_RETRY)


def _about(server: mcp_servers.Server, test: dict | None, npm: dict[str, str],
           plugins: dict[str, tuple[str, int]]) -> list[dict]:
    """What it does, best first: Claude's summary, the server's own words, its package's, its plugin's."""
    about: list[dict] = []
    if test and test.get("summary"):
        about.append({"source": "claude", "text": test["summary"]})
    if test and (words := mcp_about.first_paragraph(test.get("instructions", ""))):
        about.append({"source": "server", "text": words})
    argv = _argv(server)
    if package := mcp_about.local_package(argv):
        about.append({"source": "package", "name": package["name"], "text": package["description"]})
    if (name := mcp_about.npm_package(argv)) and npm.get(name):
        about.append({"source": "npm", "name": name, "text": npm[name]})
    text, shared = plugins.get(server.plugin, ("", 0))
    if server.scope == "plugin" and text:
        about.append({"source": "plugin", "name": server.plugin.partition("@")[0], "text": text, "shared": shared})
    return about


def _summary(job: Job, server: mcp_servers.Server, result: mcp_probe.ProbeResult, model: str) -> dict:
    """Claude's one-sentence summary of a tested server's tools. It sees the server's name, instructions and tools,
    never its command, arguments or env."""
    job.step("Asking Claude what it does")
    prompt = mcp_about.summary_prompt(server.name, result.instructions,
                                      [(t.name, t.description) for t in result.tools])
    try:
        text = mcp_about.clean_summary(mcp_about.ask_claude(prompt, model))
    except (RuntimeError, OSError, ValueError) as e:
        return {"summary_error": mcp_risks.scrub(str(e), server.public())[:300]}
    return {"summary": mcp_risks.scrub(text, server.public())} if text else {}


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
            "instructions": mcp_risks.scrub(result.instructions[:2000], server.public()),
            "tools": [{"name": t.name,
                       "description": mcp_about.clip(mcp_risks.scrub(t.description, server.public()), TOOL_TEXT)}
                      for t in result.tools],
            "at_start": result.at_start, "all_tools": result.all_tools,
            "loaded": mcp_probe.tokens_loaded(result, tool_search, always if isinstance(always, bool) else None)}
