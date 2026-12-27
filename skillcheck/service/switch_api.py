"""The engine's switch requests: where a skill is on (on or not everywhere, the other way round in the projects
picked, and off or user-only where it isn't on), plugins on or off (everywhere or in one project), undo, the Plugins page,
and the copies of a skill that share its name."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from .. import claude_code, switches
from .jobs import Jobs
from .plugin_switch import PluginSwitch
from .protocol import ApiError
from .set_switch import SetSwitch
from .skill_switch import EVERYWHERE, OFF, RESTS, TURNS, SkillSwitch, is_personal, project_of_row
from .store import Store
from .switch_log import SwitchLog
from .workspace import Workspace


def need(p: dict, key: str) -> str:
    value = p.get(key)
    if not isinstance(value, str) or not value:
        raise ApiError(f"Missing {key}")
    return value


def _switch(p: dict) -> tuple[str, str]:
    turn, scope = need(p, "turn"), need(p, "scope")
    if turn not in TURNS:
        raise ApiError("turn must be on or off")
    return turn, scope


def _choice(p: dict) -> tuple[str, list[str], str]:
    base, except_in, rest = need(p, "base"), p.get("except_in", []), p.get("rest", OFF)
    if base not in TURNS:
        raise ApiError("base must be on or off")
    if rest not in RESTS:
        raise ApiError("rest must be off or user")
    if not isinstance(except_in, list) or not all(isinstance(x, str) and x for x in except_in):
        raise ApiError("except_in must be a list of project folders")
    return base, except_in, rest


class SwitchApi:
    def __init__(self, store: Store, workspace: Workspace, jobs: Jobs, user_home: Path, app_home: Path,
                 rows: Callable[[], list[dict]], cli=None) -> None:
        self.store = store
        self.workspace = workspace
        self.jobs = jobs
        self.rows = rows
        self.home = user_home
        self.log = SwitchLog(store, app_home / "settings-backups")
        self.skills = SkillSwitch(self.log, user_home)
        self.plugins = PluginSwitch(self.log, user_home, cli)
        self.sets = SetSwitch(self.log, user_home, self.skills, self.plugins)

    def handlers(self) -> dict[str, Callable[[dict], Any]]:
        return {
            "switch.skill.where": lambda p: self.skills.where(self.workspace.skill(need(p, "skill_id"))),
            "switch.skill.set.preview": self.skill_set_preview,
            "switch.skill.set.apply": self.skill_set_apply,
            "switch.set.where": lambda p: self.sets.where(need(p, "ref")),
            "switch.set.preview": lambda p: self.sets.preview(need(p, "ref"), *_choice(p)),
            "switch.set.apply": self.set_apply,
            "switch.plugin.preview": lambda p: self.plugins.preview(need(p, "plugin_id"), *_switch(p)),
            "switch.plugin.apply": self.plugin_apply,
            "switch.undo": self.undo,
            "plugins.list": lambda p: self.plugins.list(self.rows()),
        }

    # ------------------------------------------------------------------ for the skill list and page
    def snapshot(self) -> switches.Snapshot:
        """The switches as the settings files hold them now; changes made elsewhere are logged on the way."""
        snap = self.skills.snapshot()
        self.log.observe(snap)
        return snap

    def info(self, row: dict, snap: switches.Snapshot) -> dict | None:
        return self.skills.info(row, snap)

    def same_name(self, row: dict, rows: list[dict], snap: switches.Snapshot) -> list[dict]:
        """The other skills called the same, and how Claude Code treats each: a plugin's copy runs under its
        plugin's name; a global copy runs before a project's; a switch, going by name, covers both."""
        out = []
        for other in rows:
            if other["id"] == row["id"] or other["name"] != row["name"]:
                continue
            o = other.get("origin") or {}
            if o.get("via") == "plugin":
                role = "plugin"
            elif o.get("via") == "claude_ai":
                role = "claude_ai"
            elif is_personal(other):
                role = "global"
            elif o.get("applies") == "aside":
                role = "aside"
            else:
                # The switch goes by name, so in a project where the global copy is off, this copy is off too.
                own = project_of_row(other)
                if own is not None and snap.effective(own, switches.SKILLS, other["name"]) == "off":
                    role = "off"
                elif any(is_personal(r) and r["name"] == other["name"] for r in rows):
                    role = "project_shadowed"
                else:
                    role = "project"
            out.append({"id": other["id"], "name": other["name"], "origin": o, "role": role,
                        "switch": self.skills.info(other, snap)})
        return out

    def changes(self, row: dict) -> list[dict]:
        return self.skills.changes(row)

    def skill_set_preview(self, p: dict) -> dict:
        base, except_in, rest = _choice(p)
        return self.skills.set_preview(self.workspace.skill(need(p, "skill_id")), base, except_in, self.rows(), rest)

    # ------------------------------------------------------------------ changes, as jobs
    def skill_set_apply(self, p: dict) -> dict:
        row = self.workspace.skill(need(p, "skill_id"))
        base, except_in, rest = _choice(p)

        def work(job):
            changes = self.skills.set_apply(job, row, base, except_in, self.rows(), rest)
            for r in self.rows():
                if r["name"] == row["name"]:
                    job.emit("skill.changed", {"skill_id": r["id"]})
            return changes[0]

        return self.jobs.start("switch", f"Choose where {row['name']} is on", row["id"], work).view()

    def set_apply(self, p: dict) -> dict:
        ref = need(p, "ref")
        base, except_in, rest = _choice(p)
        s, names = self.sets.names(ref)

        def work(job):
            changes = self.sets.apply(job, ref, base, except_in, rest)
            if s.plugin:
                job.emit("plugins.changed", {"plugin_id": s.plugin})
            for r in self.rows():
                if r["name"] in names:
                    job.emit("skill.changed", {"skill_id": r["id"]})
            return changes[0]

        return self.jobs.start("switch", f"Choose where {s.title} and its skills are on", ref, work).view()

    def plugin_apply(self, p: dict) -> dict:
        plugin_id = need(p, "plugin_id")
        turn, scope = _switch(p)
        where = "everywhere" if scope == EVERYWHERE else f"in {claude_code.project_label(Path(scope))}"

        def work(job):
            change = self.plugins.apply(job, plugin_id, turn, scope)
            job.emit("plugins.changed", {"plugin_id": plugin_id})
            return change

        return self.jobs.start("switch", f"Switch the plugin {plugin_id} {turn} {where}", plugin_id, work).view()

    def undo(self, p: dict) -> dict:
        change = self.store.one("SELECT * FROM switch_changes WHERE id = ?", need(p, "change_id"))
        if not change:
            raise ApiError("There is no such change to undo.")
        page = {"hooks": "Hooks", "permissions": "Permissions"}.get(change["section"])
        if page:    # its values may hold a secret; that page undoes its own changes
            raise ApiError(f"Undo this from the {page} page.")

        def work(job):
            job.step(f"Putting {change['name']} back as it was in {change['file']}")
            undone = self.log.undo(change["id"])
            if change["section"] == switches.PLUGINS:
                job.emit("plugins.changed", {"plugin_id": change["name"]})
            if change["section"].startswith("mcp."):
                job.emit("servers.changed", {"name": change["name"]})
            for r in self.rows():
                if r["name"] == change["name"]:
                    job.emit("skill.changed", {"skill_id": r["id"]})
            return undone

        return self.jobs.start("switch", f"Undo: {change['name']}", change["name"], work).view()

    def projects(self) -> list[dict]:
        return claude_code.project_choices(self.home)

    def events(self) -> tuple[list, list[Path], str]:
        """The switch history for usage matching."""
        return self.log.events(), claude_code.projects(self.home), str(switches.user_file(self.home))
