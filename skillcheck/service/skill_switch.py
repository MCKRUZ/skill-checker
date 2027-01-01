"""Switch a personal or project skill on, off or user-only with Claude Code's own skillOverrides setting.

Everywhere is the user's ~/.claude/settings.json; one project is that project's .claude/settings.local.json, which
stays on this machine. No skill folder moves, and a project's committed .claude/settings.json is never written.
Claude Code merges the entries skill by skill and the most specific file wins, so a project's local "on" brings back
a skill that is off everywhere, and only that skill (checked live on Claude Code 2.1.329, 22 Dec 2026). The setting
matches by name, so every copy with that name in the chosen place switches together; the preview lists them.

User-only ("user-invocable-only" in the setting) hides a skill from Claude while typing its name still runs it; an
"off" skill does neither (both checked live on Claude Code 2.1.355, 24 Dec 2026).

A switch is either one turn in one place (the profiles use these), or a choice of where the skill is on: on or not
everywhere, the other way round in the projects picked, and `rest` says what it is where it isn't on: off or
user-only. A choice can write several files; they are written as one batch, and undone as one.
Plugin skills are switched with their plugin, and skills synced from Claude.ai in Claude.ai.
"""
from __future__ import annotations

import os
from pathlib import Path

from .. import claude_code, switches
from ..shared_reads import within
from .protocol import ApiError
from .store import new_id
from .switch_log import SwitchLog

EVERYWHERE = "everywhere"
TURNS = ("off", "on")
ON = "on"
OFF = "off"
USER = "user"                       # the state's name here; the setting's own word for it is below
RESTS = (OFF, USER)
MIXED = "mixed"                     # off in some places and user-only in others (a project's profile can do it)
VALUES = {ON: "on", OFF: "off", USER: "user-invocable-only"}
WORDS = {ON: "on", OFF: "off", USER: "user-only"}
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


def state_of(value) -> str:
    """The state a setting's value puts a skill in; "on", "name-only" and no entry all let Claude pick it."""
    return next((s for s in RESTS if value == VALUES[s]), ON)


def global_value(now, want: str):
    """The user's entry for one state everywhere; an entry that already leaves it on (such as "name-only") is kept."""
    if want == ON:
        return now if now is not None and state_of(now) == ON else None
    return VALUES[want]


def local_value(wider, want: str, now):
    """The project's local entry that puts the skill in the state `want` there: none when the wider files already
    agree, else that state's value. An entry already doing the job that says more (such as "name-only") is kept."""
    agrees = state_of(wider) == want
    if now is not None and state_of(now) == want and (now not in VALUES.values() or not agrees):
        return now
    return None if agrees else VALUES[want]


class SkillSwitch:
    def __init__(self, log: SwitchLog, user_home: Path) -> None:
        self.log = log
        self.home = user_home

    def projects(self) -> list[Path]:
        return claude_code.projects(self.home)

    def snapshot(self) -> switches.Snapshot:
        """As the files are now, never a page's shared read: the switch log records every difference it sees here."""
        with within(None):
            return switches.Snapshot(self.home, self.projects())

    # ------------------------------------------------------------------ what the board shows
    def info(self, row: dict, snap: switches.Snapshot) -> dict | None:
        """Where the skill is on, off or user-only, for a personal or project skill; None for the rest. `state` is
        how it is everywhere ("some": on, but not in every project); the lists name the projects that differ."""
        if row.get("origin_type") != claude_code.SOURCE:
            return None
        name = row["name"]
        own = project_of_row(row)
        if own is not None:
            state, label = state_of(snap.effective(own, switches.SKILLS, name)), claude_code.project_label(own)
            return {"state": state, "off_in": [label] if state == OFF else [], "on_in": [],
                    "user_in": [label] if state == USER else []}
        if not is_personal(row):
            return None
        everywhere = state_of(snap.value(snap.user, switches.SKILLS, name))
        labels = claude_code.project_labels(snap.projects)
        differ: dict[str, list[str]] = {ON: [], OFF: [], USER: []}
        for p in snap.projects:
            state = state_of(snap.effective(p, switches.SKILLS, name))
            if state != everywhere:
                differ[state].append(labels[p])
        some = everywhere == ON and any(differ.values())
        return {"state": "some" if some else everywhere, "off_in": differ[OFF], "on_in": differ[ON],
                "user_in": differ[USER]}

    def where(self, row: dict) -> dict:
        """Where the skill is on now, as a base (on or off everywhere), the projects that differ from it, and what it
        is where it isn't on, with the projects to pick from. A project skill has only its own project, so no list."""
        own = self._kind(row)
        snap = self.snapshot()
        name = row["name"]
        if own is not None:
            state = state_of(snap.effective(own, switches.SKILLS, name))
            return {"base": ON if state == ON else OFF, "except_in": [], "rest": USER if state == USER else OFF,
                    "projects": []}
        everywhere = state_of(snap.value(snap.user, switches.SKILLS, name))
        states = {p: state_of(snap.effective(p, switches.SKILLS, name)) for p in snap.projects}
        differ = [str(p) for p, s in states.items() if (s == ON) != (everywhere == ON)]
        rests = {everywhere, *states.values()} - {ON}
        rest = MIXED if len(rests) > 1 else next(iter(rests), OFF)
        return {"base": ON if everywhere == ON else OFF, "except_in": differ, "rest": rest,
                "projects": claude_code.project_choices(self.home)}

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
            raise ApiError("Only skills imported from Claude Code can be switched here.")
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
    def _local(self, snap: switches.Snapshot, project: Path, name: str, want: str, user_after) -> dict | None:
        """The write that puts the skill in the state `want` in `project`, or None when its local file already does."""
        shared, local = switches.project_files(project)
        wider = snap.value(shared, switches.SKILLS, name)
        wider = user_after if wider is None else wider
        now = snap.value(local, switches.SKILLS, name)
        value = local_value(wider, want, now)
        if value == now:
            return None
        self._readable(local)
        return {"file": local, "project": project, "value": value, "expect": now}

    def plan(self, row: dict, turn: str, scope: str, rows: list[dict]) -> dict:
        """One turn in one place: on, off or user-only everywhere (the user's file), or in one project (its local file)."""
        if turn not in VALUES:
            raise ApiError("Unknown switch")
        project = self._check(row, scope)
        snap = self.snapshot()
        name = row["name"]
        user = switches.user_file(self.home)
        user_now = snap.value(user, switches.SKILLS, name)
        where = "everywhere" if project is None else f"in {claude_code.project_label(project)}"
        if project is None:
            value = global_value(user_now, turn)
            self._readable(user)
            write = None if value == user_now else {"file": user, "project": None, "value": value, "expect": user_now}
        else:
            write = self._local(snap, project, name, turn, user_now)
        if write is None:
            raise ApiError(f"{name} is already {WORDS[turn]} {where}.")
        texts = [self._say(name, write), f"This makes every skill named {name} {WORDS[turn]} {where}: "
                 + "; ".join(self._place(r) for r in self._copies(name, project, rows)) + "."]
        notes = [REOPEN, UNDO] + self._git_notes([write])
        if project is None:
            notes += self._kept(snap, name, turn)
        return {"writes": [write], "texts": texts, "notes": notes}

    def plan_set(self, row: dict, base: str, except_in: list[str], rows: list[dict], rest: str = OFF,
                 snap: switches.Snapshot | None = None) -> dict:
        """A choice of where the skill is on: `base` everywhere, the other way round in the projects `except_in`,
        and `rest` (off or user-only) wherever that leaves it not on. A set planning many skills passes one `snap`."""
        if base not in TURNS or rest not in RESTS:
            raise ApiError("base must be on or off, and rest off or user")
        own = self._kind(row)
        snap = snap or self.snapshot()
        known = snap.projects
        picked = [self._project(p, known) for p in except_in]
        if own is not None and any(not same_key(p, own) for p in picked):
            raise ApiError(f"This skill belongs to the project {claude_code.project_label(own)}; it only runs there.")
        keys = {claude_code.project_key(p) for p in picked}
        name = row["name"]
        user = switches.user_file(self.home)
        user_now = snap.value(user, switches.SKILLS, name)
        writes: list[dict] = []
        if own is None:
            user_after = global_value(user_now, ON if base == ON else rest)
            self._readable(user)
            if user_after != user_now:
                writes.append({"file": user, "project": None, "value": user_after, "expect": user_now})
            places = snap.projects
        else:
            user_after, places = user_now, [own]
        for p in places:
            on = (base == ON) != (claude_code.project_key(p) in keys)
            write = self._local(snap, p, name, ON if on else rest, user_after)
            writes += [write] if write else []
        if not writes:
            raise ApiError(f"{name} is already set that way.")
        texts = [self._choice(name, base, picked, own, rest)] + [self._say(name, w) for w in writes]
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
    def _choice(name: str, base: str, picked: list[Path], own: Path | None, rest: str) -> str:
        if own is not None:
            on = (base == ON) != bool(picked)
            return f"{name} will be {WORDS[ON if on else rest]} in {claude_code.project_label(own)}."
        labels = claude_code.project_labels(picked)
        listed = ", ".join(sorted(labels.values(), key=str.lower))
        if not picked:
            return f"{name} will be {WORDS[ON if base == ON else rest]} everywhere."
        if base == ON:
            but = f", where it will be {WORDS[rest]}" if rest == USER else ""
            return f"{name} will be on everywhere except {listed}{but}."
        return f"{name} will be on only in {listed}, and {WORDS[rest]} everywhere else."

    @staticmethod
    def _git_notes(writes: list[dict]) -> list[str]:
        """Said without asking git: the preview runs on every tick, and git takes a while to answer for each
        project. Saving does the real work and records what it did."""
        if not any(w["project"] is not None and w["value"] is not None for w in writes):
            return []
        return ["Where a project's git repo doesn't ignore settings.local.json yet, skillcheck tells git on this "
                "computer alone to ignore it (.git/info/exclude). Nothing committed changes."]

    @staticmethod
    def _kept(snap: switches.Snapshot, name: str, want: str) -> list[str]:
        """After a switch everywhere: the projects whose own settings keep it another way."""
        labels = claude_code.project_labels(snap.projects)
        kept: dict[str, list[str]] = {}
        for p in snap.projects:
            if any(snap.value(f, switches.SKILLS, name) is not None for f in switches.project_files(p)):
                state = state_of(snap.effective(p, switches.SKILLS, name))
                kept.setdefault(state, []).append(labels[p])
        return [f"It stays {WORDS[s]} in {', '.join(places)}, where the project's own settings say so."
                for s, places in kept.items() if s != want]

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

    def set_preview(self, row: dict, base: str, except_in: list[str], rows: list[dict], rest: str = OFF) -> dict:
        return self._preview({"skill_id": row["id"], "base": base, "except_in": except_in, "rest": rest},
                             lambda: self.plan_set(row, base, except_in, rows, rest))

    def apply(self, job, row: dict, turn: str, scope: str, rows: list[dict], batch: str | None = None) -> dict:
        return self._write(job, row["name"], self.plan(row, turn, scope, rows), batch)[0]

    def set_apply(self, job, row: dict, base: str, except_in: list[str], rows: list[dict],
                  rest: str = OFF) -> list[dict]:
        return self._write(job, row["name"], self.plan_set(row, base, except_in, rows, rest), None)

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
