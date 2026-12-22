"""Switch a personal or project skill on or off with Claude Code's own skillOverrides setting.

Everywhere is the user's ~/.claude/settings.json; one project is that project's .claude/settings.local.json, which
stays on this machine. No skill folder moves, and a project's committed .claude/settings.json is never written.
Claude Code merges the entries skill by skill and the most specific file wins, so a project's local "on" brings back
a skill that is off everywhere, and only that skill (checked live on Claude Code 2.1.329, 22 Dec 2026). The setting
matches by name, so every copy with that name in the chosen place switches together; the preview lists them.

A switch is either one turn in one place (the profiles use these), or a choice of where the skill is on: on or off
everywhere, except in the projects picked. A choice can write several files; they are written as one batch, and
undone as one. Plugin skills are switched with their plugin, and skills synced from Claude.ai in Claude.ai.
"""
from __future__ import annotations

import os
from pathlib import Path

from .. import claude_code, switches
from .protocol import ApiError
from .store import new_id
from .switch_log import SwitchLog

EVERYWHERE = "everywhere"
TURNS = ("off", "on")
OFF = "off"
REOPEN = ("Claude Code sessions that are already open may keep their skill list until you restart them or run "
          "/reload-plugins.")
UNDO = "No skill folder moves or changes; Undo puts every setting back as it was."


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


def is_on(value) -> bool:
    """Only "off" hides a skill; "on", "name-only" and "user-invocable-only" (or no entry) leave it loaded."""
    return value != OFF


def global_value(now, on: bool):
    """The user's entry for on or off everywhere; an entry that already leaves it on (such as "name-only") is kept."""
    if on:
        return now if now is not None and is_on(now) else None
    return OFF


def local_value(wider, on: bool, now):
    """The project's local entry that makes the skill on there exactly when `on`: none when the wider files already
    agree, else "on" or "off". An entry already doing the job that says more than on or off is kept."""
    if now is not None and is_on(now) == on and (now not in ("on", OFF) or is_on(wider) != on):
        return now
    return None if is_on(wider) == on else ("on" if on else OFF)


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
            off = snap.effective(own, switches.SKILLS, name) == OFF
            return {"state": "off" if off else "on", "off_in": [claude_code.project_label(own)] if off else [], "on_in": []}
        if not is_personal(row):
            return None
        everywhere = snap.value(snap.user, switches.SKILLS, name) == OFF
        labels = claude_code.project_labels(snap.projects)
        off_in = [labels[p] for p in snap.projects if snap.effective(p, switches.SKILLS, name) == OFF]
        on_in = [labels[p] for p in snap.projects if snap.effective(p, switches.SKILLS, name) != OFF]
        if everywhere:
            return {"state": "off", "off_in": [], "on_in": on_in}
        return {"state": "some" if off_in else "on", "off_in": off_in, "on_in": []}

    def where(self, row: dict) -> dict:
        """Where the skill is on now, as a base (on or off everywhere) and the projects that differ from it, with
        the projects to pick from. A project skill has only its own project, so no list."""
        own = self._kind(row)
        snap = self.snapshot()
        name = row["name"]
        if own is not None:
            on = is_on(snap.effective(own, switches.SKILLS, name))
            return {"base": "on" if on else OFF, "except_in": [], "projects": []}
        base_on = is_on(snap.value(snap.user, switches.SKILLS, name))
        differ = [str(p) for p in snap.projects if is_on(snap.effective(p, switches.SKILLS, name)) != base_on]
        return {"base": "on" if base_on else OFF, "except_in": differ, "projects": claude_code.project_choices(self.home)}

    # ------------------------------------------------------------------ checks
    def _project(self, scope: str, known: list[Path] | None = None) -> Path:
        match = next((p for p in (known if known is not None else self.projects()) if same_key(p, scope)), None)
        if not match:
            raise ApiError("Pick one of the projects Claude Code has opened.")
        return match

    @staticmethod
    def _kind(row: dict) -> Path | None:
        """The project a project skill belongs to (None: a personal skill), or why it can't be switched here."""
        o = _origin(row)
        if row.get("origin_type") != claude_code.SOURCE:
            raise ApiError("Only skills imported from Claude Code can be switched on or off here.")
        if o.get("via") == "plugin":
            raise ApiError(f"This skill comes from the plugin {o.get('plugin')}. Claude Code switches plugin skills "
                           "with their plugin, so switch the plugin on the Plugins page.")
        if o.get("via") == "claude_ai":
            raise ApiError("This skill is synced from your Claude.ai account, so switch it in Claude.ai.")
        return project_of_row(row)

    def _check(self, row: dict, scope: str) -> Path | None:
        """The project the change is for (None: everywhere), or why it can't be made."""
        own = self._kind(row)
        if scope == EVERYWHERE:
            if own is not None:
                raise ApiError(f"This skill belongs to the project {claude_code.project_label(own)}; switch it there.")
            return None
        project = self._project(scope)
        if own is not None and not same_key(own, project):
            raise ApiError(f"This skill belongs to the project {claude_code.project_label(own)}, not {claude_code.project_label(project)}.")
        return project

    @staticmethod
    def _readable(file: Path) -> None:
        try:
            switches.read(file)
        except switches.SettingsError as e:
            raise ApiError(str(e)) from e

    # ------------------------------------------------------------------ planning
    def _local(self, snap: switches.Snapshot, project: Path, name: str, on: bool, user_after) -> dict | None:
        """The write that makes the skill on (or off) in `project`, or None when its local file already does."""
        shared, local = switches.project_files(project)
        wider = snap.value(shared, switches.SKILLS, name)
        wider = user_after if wider is None else wider
        now = snap.value(local, switches.SKILLS, name)
        value = local_value(wider, on, now)
        if value == now:
            return None
        self._readable(local)
        return {"file": local, "project": project, "value": value, "expect": now}

    def plan(self, row: dict, turn: str, scope: str, rows: list[dict]) -> dict:
        """One turn in one place: on or off everywhere (the user's file), or in one project (its local file)."""
        if turn not in TURNS:
            raise ApiError("Unknown switch")
        project = self._check(row, scope)
        snap = self.snapshot()
        name = row["name"]
        user = switches.user_file(self.home)
        user_now = snap.value(user, switches.SKILLS, name)
        where = "everywhere" if project is None else f"in {claude_code.project_label(project)}"
        if project is None:
            value = global_value(user_now, turn == "on")
            self._readable(user)
            write = None if value == user_now else {"file": user, "project": None, "value": value, "expect": user_now}
        else:
            write = self._local(snap, project, name, turn == "on", user_now)
        if write is None:
            raise ApiError(f"{name} is already {turn} {where}.")
        texts = [self._say(name, write), f"This switches {turn} every skill named {name} {where}: "
                 + "; ".join(self._place(r) for r in self._copies(name, project, rows)) + "."]
        notes = [REOPEN, UNDO] + self._git_notes([write])
        if project is None:
            notes += self._kept(snap, name, turn == "on")
        return {"writes": [write], "texts": texts, "notes": notes}

    def plan_set(self, row: dict, base: str, except_in: list[str], rows: list[dict]) -> dict:
        """A choice of where the skill is on: `base` everywhere, the other way round in the projects `except_in`."""
        if base not in TURNS:
            raise ApiError("base must be on or off")
        own = self._kind(row)
        known = self.projects()
        picked = [self._project(p, known) for p in except_in]
        if own is not None and any(not same_key(p, own) for p in picked):
            raise ApiError(f"This skill belongs to the project {claude_code.project_label(own)}; it only runs there.")
        keys = {claude_code.project_key(p) for p in picked}
        snap = self.snapshot()
        name = row["name"]
        user = switches.user_file(self.home)
        user_now = snap.value(user, switches.SKILLS, name)
        writes: list[dict] = []
        if own is None:
            user_after = global_value(user_now, base == "on")
            self._readable(user)
            if user_after != user_now:
                writes.append({"file": user, "project": None, "value": user_after, "expect": user_now})
            places = snap.projects
        else:
            user_after, places = user_now, [own]
        for p in places:
            on = (base == "on") != (claude_code.project_key(p) in keys)
            write = self._local(snap, p, name, on, user_after)
            writes += [write] if write else []
        if not writes:
            raise ApiError(f"{name} is already set that way.")
        texts = [self._choice(name, base, picked, own)] + [self._say(name, w) for w in writes]
        texts.append(f"It covers every skill named {name}: "
                     + "; ".join(self._place(r) for r in self._copies(name, own, rows)) + ".")
        return {"writes": writes, "texts": texts, "notes": [REOPEN, UNDO] + self._git_notes(writes)}

    # ------------------------------------------------------------------ words
    @staticmethod
    def _say(name: str, write: dict) -> str:
        if write["value"] is None:
            return f'Remove "{name}" from skillOverrides in {write["file"]}.'
        return f'Set "{name}": "{write["value"]}" under skillOverrides in {write["file"]}.'

    @staticmethod
    def _choice(name: str, base: str, picked: list[Path], own: Path | None) -> str:
        if own is not None:
            on = (base == "on") != bool(picked)
            return f"{name} will be {'on' if on else 'off'} in {claude_code.project_label(own)}."
        labels = claude_code.project_labels(picked)
        listed = ", ".join(sorted(labels.values(), key=str.lower))
        if not picked:
            return f"{name} will be {base} everywhere."
        if base == "on":
            return f"{name} will be on everywhere except {listed}."
        return f"{name} will be on only in {listed}, and off everywhere else."

    @staticmethod
    def _git_notes(writes: list[dict]) -> list[str]:
        """Said without asking git: the preview runs on every tick, and git takes a while to answer for each
        project. Saving does the real work and records what it did."""
        if not any(w["project"] is not None and w["value"] is not None for w in writes):
            return []
        return ["Where a project's git repo doesn't ignore settings.local.json yet, skillcheck tells git on this "
                "computer alone to ignore it (.git/info/exclude). Nothing committed changes."]

    @staticmethod
    def _kept(snap: switches.Snapshot, name: str, on: bool) -> list[str]:
        """After a switch everywhere: the projects whose own settings keep it the other way."""
        labels = claude_code.project_labels(snap.projects)
        kept = [labels[p] for p in snap.projects if any(
            (v := snap.value(f, switches.SKILLS, name)) is not None and is_on(v) != on
            for f in switches.project_files(p))]
        if not kept:
            return []
        how = "off" if on else "on"
        return [f"It stays {how} in {', '.join(kept)}, where the project's own settings switch it {how}."]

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
    @staticmethod
    def _preview(base: dict, make) -> dict:
        try:
            plan = make()
        except ApiError as e:
            return {**base, "allowed": False, "reason": str(e), "steps": [], "notes": []}
        return {**base, "allowed": True, "reason": "", "steps": plan["texts"], "notes": plan["notes"]}

    def preview(self, row: dict, turn: str, scope: str, rows: list[dict]) -> dict:
        return self._preview({"skill_id": row["id"], "turn": turn, "scope": scope},
                             lambda: self.plan(row, turn, scope, rows))

    def set_preview(self, row: dict, base: str, except_in: list[str], rows: list[dict]) -> dict:
        return self._preview({"skill_id": row["id"], "base": base, "except_in": except_in},
                             lambda: self.plan_set(row, base, except_in, rows))

    def apply(self, job, row: dict, turn: str, scope: str, rows: list[dict], batch: str | None = None) -> dict:
        return self._write(job, row["name"], self.plan(row, turn, scope, rows), batch)[0]

    def set_apply(self, job, row: dict, base: str, except_in: list[str], rows: list[dict]) -> list[dict]:
        return self._write(job, row["name"], self.plan_set(row, base, except_in, rows), None)

    def _write(self, job, name: str, plan: dict, batch: str | None) -> list[dict]:
        for text in plan["texts"]:
            job.step(text)
        texts = list(plan["texts"])
        for w in plan["writes"]:
            if w["project"] is not None and w["value"] is not None:
                try:
                    done = switches.keep_out_of_git(w["project"])
                except OSError as e:
                    raise ApiError(f"Couldn't tell git to ignore the local settings file: {e}") from e
                texts += [done] if done else []
        if batch is None and len(plan["writes"]) > 1:
            batch = new_id("swb")
        return self.log.write_many(switches.SKILLS, name, plan["writes"], texts, batch)

    def changes(self, row: dict) -> list[dict]:
        return self.log.for_name(switches.SKILLS, row["name"])
