"""Switch a personal or project skill off (or back on) with Claude Code's own skillOverrides setting.

Off everywhere writes the user's ~/.claude/settings.json; off in one project writes that project's
.claude/settings.local.json, which stays on this machine. No skill folder moves. Claude Code matches the
setting by name, so every copy with that name in the chosen place goes off together; the preview lists them.
Plugin skills are switched with their plugin, and skills synced from Claude.ai in Claude.ai.
"""
from __future__ import annotations

import os
from pathlib import Path

from .. import claude_code, switches
from .protocol import ApiError
from .switch_log import SwitchLog

EVERYWHERE = "everywhere"
TURNS = ("off", "on")
REOPEN = ("Claude Code sessions that are already open may keep their skill list until you restart them or run "
          "/reload-plugins.")


def _origin(row: dict) -> dict:
    return row.get("origin") or {}


def is_personal(row: dict) -> bool:
    """A skill Claude Code loads from the personal skills folder now. A global copy set aside counts when its
    entry is back there (a skills installer re-links pack skills on update)."""
    o = _origin(row)
    if o.get("via") in ("plugin", "claude_ai"):
        return False
    back = o.get("applies") == "aside" and bool(o.get("path")) and os.path.lexists(str(o["path"]))
    return o.get("applies") == "global" or back


def project_of_row(row: dict) -> Path | None:
    o = _origin(row)
    return Path(o["project"]) if o.get("applies") == "project" and o.get("via") != "plugin" else None


def same_key(a: Path | str, b: Path | str) -> bool:
    return claude_code.project_key(Path(a)) == claude_code.project_key(Path(b))


class SkillSwitch:
    def __init__(self, log: SwitchLog, user_home: Path) -> None:
        self.log = log
        self.home = user_home

    def projects(self) -> list[Path]:
        return claude_code.projects(self.home)

    def snapshot(self) -> switches.Snapshot:
        return switches.Snapshot(self.home, self.projects())

    # ------------------------------------------------------------------ what the board shows
    def info(self, row: dict, snap: switches.Snapshot) -> dict | None:
        """Where the skill is switched off, for a personal or project skill; None for the rest."""
        if row.get("origin_type") != claude_code.SOURCE:
            return None
        name = row["name"]
        own = project_of_row(row)
        if own is not None:
            off = snap.effective(own, switches.SKILLS, name) == "off"
            return {"state": "off" if off else "on", "off_in": [claude_code.project_label(own)] if off else [], "on_in": []}
        if not is_personal(row):
            return None
        everywhere = snap.value(snap.user, switches.SKILLS, name) == "off"
        labels = claude_code.project_labels(snap.projects)
        off_in = [labels[p] for p in snap.projects if snap.effective(p, switches.SKILLS, name) == "off"]
        on_in = [labels[p] for p in snap.projects if snap.effective(p, switches.SKILLS, name) != "off"]
        if everywhere:
            return {"state": "off", "off_in": [], "on_in": on_in}
        return {"state": "some" if off_in else "on", "off_in": off_in, "on_in": []}

    # ------------------------------------------------------------------ planning
    def _project(self, scope: str) -> Path:
        match = next((p for p in self.projects() if same_key(p, scope)), None)
        if not match:
            raise ApiError("Pick one of the projects Claude Code has opened.")
        return match

    def _check(self, row: dict, scope: str) -> Path | None:
        """The project the change is for (None: everywhere), or why it can't be made."""
        o = _origin(row)
        if row.get("origin_type") != claude_code.SOURCE:
            raise ApiError("Only skills imported from Claude Code can be switched on or off here.")
        if o.get("via") == "plugin":
            raise ApiError(f"This skill comes from the plugin {o.get('plugin')}. Claude Code switches plugin skills "
                           "with their plugin, so switch the plugin on the Plugins page.")
        if o.get("via") == "claude_ai":
            raise ApiError("This skill is synced from your Claude.ai account, so switch it in Claude.ai.")
        own = project_of_row(row)
        if scope == EVERYWHERE:
            if own is not None:
                raise ApiError(f"This skill belongs to the project {claude_code.project_label(own)}; switch it there.")
            return None
        project = self._project(scope)
        if own is not None and not same_key(own, project):
            raise ApiError(f"This skill belongs to the project {claude_code.project_label(own)}, not {claude_code.project_label(project)}.")
        return project

    def plan(self, row: dict, turn: str, scope: str, rows: list[dict]) -> dict:
        if turn not in TURNS:
            raise ApiError("Unknown switch")
        project = self._check(row, scope)
        snap = self.snapshot()
        name = row["name"]
        file = switches.user_file(self.home) if project is None else switches.project_files(project)[1]
        try:
            switches.read(file)
        except switches.SettingsError as e:
            raise ApiError(str(e)) from e
        current = snap.value(file, switches.SKILLS, name)
        now = snap.effective(project, switches.SKILLS, name)
        where = "everywhere" if project is None else f"in {claude_code.project_label(project)}"
        if turn == "off":
            if now == "off":
                raise ApiError(f"{name} is already off {where}.")
            value = "off"
            say = f'Set "{name}": "off" under skillOverrides in {file}.'
        else:
            if current != "off":
                raise ApiError(self._why_off(name, project, snap) if now == "off" else f"{name} is already on {where}.")
            value = None
            say = f'Remove "{name}": "off" from skillOverrides in {file}.'
        copies = self._copies(name, project, rows)
        texts = [say, f"This switches {turn} every skill named {name} {where}: "
                      + "; ".join(self._place(r) for r in copies) + "."]
        notes = [REOPEN, "No skill folder moves or changes; Undo puts the setting back as it was."]
        if project is not None and switches.needs_git_ignore(project):
            notes.append(f"Nothing ignores {file.name} in this project's git repo yet, so skillcheck will tell git "
                         "on this computer alone to ignore it (.git/info/exclude). Nothing committed changes.")
        if turn == "on" and project is None:
            labels = claude_code.project_labels(snap.projects)
            still = [labels[p] for p in snap.projects if any(
                snap.value(f, switches.SKILLS, name) == "off" for f in switches.project_files(p))]
            if still:
                notes.append(f"It stays off in {', '.join(still)}, where the project's own settings switch it off.")
        return {"file": file, "project": project, "value": value, "expect": current, "texts": texts, "notes": notes}

    @staticmethod
    def _why_off(name: str, project: Path | None, snap: switches.Snapshot) -> str:
        if project is not None and snap.value(snap.user, switches.SKILLS, name) == "off":
            return f"{name} is off everywhere, in your own settings. Switch it on everywhere instead."
        return (f"{name} is switched off by {claude_code.project_label(project)}'s shared settings file (.claude/settings.json), which "
                "goes into git. skillcheck doesn't change committed files.") if project else f"{name} is on."

    @staticmethod
    def _copies(name: str, project: Path | None, rows: list[dict]) -> list[dict]:
        out = []
        for r in rows:
            if r["name"] != name or r.get("origin_type") != claude_code.SOURCE:
                continue
            own = project_of_row(r)
            if is_personal(r) or (own is not None and (project is None or same_key(own, project))):
                out.append(r)
        return out

    @staticmethod
    def _place(row: dict) -> str:
        own = project_of_row(row)
        return f"the copy in {claude_code.project_label(own)}" if own else f"your global copy ({_origin(row).get('via') or 'own'})"

    # ------------------------------------------------------------------ preview, apply
    def preview(self, row: dict, turn: str, scope: str, rows: list[dict]) -> dict:
        base = {"skill_id": row["id"], "turn": turn, "scope": scope}
        try:
            plan = self.plan(row, turn, scope, rows)
        except ApiError as e:
            return {**base, "allowed": False, "reason": str(e), "steps": [], "notes": []}
        return {**base, "allowed": True, "reason": "", "steps": plan["texts"], "notes": plan["notes"]}

    def apply(self, job, row: dict, turn: str, scope: str, rows: list[dict], batch: str | None = None) -> dict:
        plan = self.plan(row, turn, scope, rows)
        for text in plan["texts"]:
            job.step(text)
        texts = list(plan["texts"])
        if plan["project"] is not None:
            try:
                done = switches.keep_out_of_git(plan["project"])
            except OSError as e:
                raise ApiError(f"Couldn't tell git to ignore the local settings file: {e}") from e
            texts += [done] if done else []
        return self.log.write(switches.SKILLS, row["name"], plan["file"], plan["project"], plan["value"],
                              plan["expect"], texts, batch)

    def changes(self, row: dict) -> list[dict]:
        return self.log.for_name(switches.SKILLS, row["name"])
