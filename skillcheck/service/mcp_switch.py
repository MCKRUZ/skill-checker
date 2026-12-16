"""Tool (MCP) servers on or off per project, and a project's own servers approved or rejected, in the lists Claude
Code itself reads (mcp_servers says how each was measured):

  * off in a project: the server's name in projects[<path>].disabledMcpServers in ~/.claude.json, the list Claude
    Code's /mcp menu writes. On: the name taken out again, under every spelling of the project's path.
  * approve or reject a project's .mcp.json server: enabledMcpjsonServers / disabledMcpjsonServers in that project's
    .claude/settings.local.json, which stays on this machine. A reject in any other file still wins, so approving
    is refused while one is there, and the refusal names the file.

"Everywhere" is every project Claude Code has opened where the server would start; a project opened later is not
covered, and the preview says so. One switch is one batch in the change log, so Undo puts it all back at once.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .. import mcp_servers as m
from .. import switches
from ..claude_code import _read_json, project_key, project_label
from .protocol import ApiError
from .skill_switch import EVERYWHERE, same_key
from .store import new_id
from .switch_log import SwitchLog

ACTIONS = ("on", "off", "approve", "reject")
SECTIONS = {m.DISABLED: "mcp.off", m.APPROVED: "mcp.approved", m.REJECTS: "mcp.rejected"}
REOPEN = "Claude Code sessions that are already open keep the servers they started with; new sessions follow this."


@dataclass(frozen=True)
class Edit:
    list_name: str
    file: Path
    keys: tuple[str, ...]
    project: Path
    member: bool

    def text(self, name: str) -> str:
        where = f"for {project_label(self.project)} in {self.file}" if self.keys[0] == "projects" else f"in {self.file}"
        return f"{'Add' if self.member else 'Take'} {name} {'to' if self.member else 'out of'} {self.list_name} {where}."


def _spellings(data: dict) -> dict[str, list[str]]:
    """For each project, every key ~/.claude.json keeps it under (one folder can be written with either slash)."""
    out: dict[str, list[str]] = {}
    for k, e in (data.get("projects") or {}).items():
        if isinstance(e, dict):
            out.setdefault(project_key(Path(k)), []).append(k)
    return out


def _listed(source: dict, list_name: str, name: str) -> bool:
    values = source.get(list_name)
    return isinstance(values, list) and name in values


class McpSwitch:
    def __init__(self, log: SwitchLog, user_home: Path) -> None:
        self.log = log
        self.home = user_home
        self.config = user_home / ".claude.json"

    # ------------------------------------------------------------------ planning
    def plan(self, key: str, action: str, scope: str) -> dict:
        if action not in ACTIONS:
            raise ApiError("action must be on, off, approve or reject")
        inv = m.inventory(self.home)
        server = next((s for s in inv.servers if s.key == key), None)
        if server is None:
            raise ApiError("That MCP server isn't in Claude Code's config any more.")
        if action in ("on", "off"):
            edits, rows, notes = self._turn(inv, server, action, scope)
        else:
            edits, rows, notes = self._approval(inv, server, action, scope)
        return {"server": server, "edits": edits, "projects": rows, "notes": notes + [REOPEN],
                "steps": [e.text(server.name) for e in edits]}

    def _project(self, inv: m.Inventory, scope: str) -> Path:
        found = next((p for p in inv.projects if same_key(p, scope)), None)
        if found is None:
            raise ApiError("Pick one of the projects Claude Code has opened.")
        return found

    @staticmethod
    def _why_not(inv: m.Inventory, server: m.Server, project: Path, state: str) -> str:
        if state == m.SHADOWED:
            w = inv.winner(server.name, project)
            return (f"In {inv.label(project)}, the {w.scope if w else 'other'} copy of {server.name} starts instead of this "
                    "one; switch that copy.")
        return f"Its plugin {server.plugin} is off in {inv.label(project)}; switch the plugin on first."

    def _turn(self, inv: m.Inventory, server: m.Server, action: str, scope: str):
        single = scope != EVERYWHERE
        targets = [self._project(inv, scope)] if single else list(inv.projects)
        data = _read_json(self.config)
        spellings = _spellings(data)
        edits: list[Edit] = []
        rows: list[dict] = []
        for p in targets:
            state = inv.state(server, p)
            if state is None:
                if single:
                    raise ApiError(f"{server.name} doesn't start in {inv.label(p)}: it belongs to another project.")
                continue
            if state in (m.SHADOWED, m.PLUGIN_OFF):
                if single:
                    raise ApiError(self._why_not(inv, server, p, state))
                continue
            if action == "off" and state not in (m.OFF, m.REJECTED):
                edits.append(Edit(m.DISABLED, self.config, ("projects", inv.project_entry_key(p), m.DISABLED), p,
                                  True))
                after = m.OFF
            elif action == "on" and state == m.OFF:
                edits += [Edit(m.DISABLED, self.config, ("projects", k, m.DISABLED), p, False)
                          for k in spellings.get(project_key(p), []) if _listed(data["projects"][k], m.DISABLED, server.name)]
                after = inv.state(server, p, ignore_off=True)
            else:
                continue
            rows.append({"project": str(p), "name": inv.label(p), "before": state, "after": after})
        if not rows:
            raise ApiError(f"{server.name} is already {action} {'there' if single else 'everywhere it starts'}.")
        notes = []
        if not single and action == "off" and server.project is None:
            notes.append(f"Projects Claude Code has not opened yet will still start {server.name}: Claude Code keeps "
                         "this switch per project.")
        if action == "on" and any(r["after"] == m.PENDING for r in rows):
            notes.append(f"{server.name} still waits for approval in its project before it starts.")
        return edits, rows, notes

    def _rejected_elsewhere(self, server: m.Server, project: Path) -> Path | None:
        """The first file other than the project's local settings whose reject list holds the server."""
        data = _read_json(self.config)
        entries = [data["projects"][k] for k in _spellings(data).get(project_key(project), [])]
        trusted = any(e.get("hasTrustDialogAccepted") is True for e in entries)
        files = [switches.user_file(self.home)] + ([project / ".claude" / switches.SHARED] if trusted else [])
        hit = next((f for f in files if _listed(_read_json(f), m.REJECTS, server.name)), None)
        if hit is None and any(_listed(e, m.REJECTS, server.name) for e in entries):
            hit = self.config
        return hit

    def _approval(self, inv: m.Inventory, server: m.Server, action: str, scope: str):
        if server.scope != "project" or server.project is None:
            raise ApiError("Only a project's own servers (from its .mcp.json) are approved or rejected; switch this "
                           "one on or off instead.")
        if scope == EVERYWHERE or not same_key(scope, server.project):
            raise ApiError(f"{server.name} belongs to {inv.label(server.project)}; approve or reject it there.")
        p = self._project(inv, scope)
        state = inv.state(server, p)
        local = p / ".claude" / switches.LOCAL
        try:
            data = switches.read(local)
        except switches.SettingsError as e:
            raise ApiError(str(e)) from e
        edits: list[Edit] = []
        if action == "approve":
            if state not in (m.PENDING, m.REJECTED):
                raise ApiError(f"{server.name} is already approved in {inv.label(p)}.")
            elsewhere = self._rejected_elsewhere(server, p)
            if elsewhere is not None:
                raise ApiError(f"{server.name} is rejected in {elsewhere}, and a reject anywhere wins, so approving it "
                               "here wouldn't start it. Take it out of that file's reject list first.")
            if _listed(data, m.REJECTS, server.name):
                edits.append(Edit(m.REJECTS, local, (m.REJECTS,), p, False))
            if not _listed(data, m.APPROVED, server.name):
                edits.append(Edit(m.APPROVED, local, (m.APPROVED,), p, True))
            after = m.OFF if server.name in inv.disabled(p) else m.ON
        else:
            if state == m.REJECTED:
                raise ApiError(f"{server.name} is already rejected in {inv.label(p)}.")
            edits.append(Edit(m.REJECTS, local, (m.REJECTS,), p, True))
            after = m.REJECTED
        notes = []
        if switches.needs_git_ignore(p):
            notes.append(f"Nothing ignores {local.name} in this project's git repo yet, so skillcheck will tell git "
                         "on this computer alone to ignore it (.git/info/exclude). Nothing committed changes.")
        return edits, [{"project": str(p), "name": inv.label(p), "before": state, "after": after}], notes

    # ------------------------------------------------------------------ preview and apply
    def preview(self, key: str, action: str, scope: str) -> dict:
        base = {"key": key, "action": action, "scope": scope}
        try:
            plan = self.plan(key, action, scope)
        except ApiError as e:
            return {**base, "allowed": False, "reason": str(e), "steps": [], "notes": [], "projects": []}
        return {**base, "allowed": True, "reason": "", "steps": plan["steps"], "notes": plan["notes"],
                "projects": plan["projects"]}

    def apply(self, job, key: str, action: str, scope: str, batch: str | None = None) -> dict:
        """Write the switch as one batch (the caller's, when it is part of a larger one), each file once; a switch
        never lands half done."""
        plan = self.plan(key, action, scope)
        name = plan["server"].name
        batch = batch or new_id("batch")
        if action in ("approve", "reject"):
            told = switches.keep_out_of_git(plan["edits"][0].project)
            if told:
                job.step(told)
        for step in plan["steps"]:
            job.step(step)
        done = self.log.set_members([{"section": SECTIONS[e.list_name], "name": name, "file": e.file,
                                      "keys": e.keys, "project": e.project, "member": e.member,
                                      "texts": [e.text(name)]} for e in plan["edits"]], batch)
        return {"batch": batch, "changes": done}
