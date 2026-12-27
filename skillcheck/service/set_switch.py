"""Choose where a whole set of skills is on in one go, with the same choice a single skill has (on or off everywhere,
the other way round in the projects picked, and off or user-only where it isn't on).

Three kinds of set, all read live from the skill folders:
  * a suite: a personal skill whose folder holds other personal skills (a course toolkit whose repo carries its own
    skills, each linked into the skills folder). The suite is where its lead skill is.
  * a pack: the personal skills one skill installer brought from one repo, two or more. With no lead, the pack is
    where most of its skills are; a tie goes to the skill whose name sorts first.
  * a plugin. Claude Code switches a plugin's skills only through the plugin (skillOverrides doesn't reach them), so
    every skill moves with it, and there is no user-only.

In a suite or pack a skill follows the set only while it is set the same way as the set: everywhere and in every
project Claude Code knows. One set another way by hand keeps its own setting; set back the same way, it follows again.
One choice is written as one batch and undone as one.
"""
from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .. import claude_code, switches
from .plugin_switch import SYNCED_WARNING, PluginSwitch
from .protocol import ApiError
from .skill_switch import OFF, ON, REOPEN, RESTS, TURNS, WORDS, SkillSwitch, same_key, state_of
from .store import new_id
from .switch_log import SwitchLog

SUITE, PACK, PLUGIN = "suite", "pack", "plugin"
SET_BATCH = "sws"       # a set's own choices; its history leaves out each skill switched alone
KEEP = 30.0             # seconds the sets found for a preview are reused
PERSONAL = ("own", "link", "project_link", "pack")
UNDO = "Undo puts every setting of this choice back as it was."
BY_NAME = ("Claude Code switches a skill by its name, so a project's own copy with the same name switches with it.")


@dataclass(frozen=True)
class Member:
    found: claude_code.Found
    name: str

    def row(self) -> dict:
        """The skill as the single-skill switch takes it."""
        return {"origin_type": claude_code.SOURCE, "name": self.name, "origin": self.found.origin, "id": self.found.ref}


@dataclass(frozen=True)
class SkillSet:
    kind: str
    title: str
    lead: Member | None
    members: tuple[Member, ...]     # not the lead
    plugin: str = ""

    def everyone(self) -> list[Member]:
        return ([self.lead] if self.lead else []) + list(self.members)


def _personal(f: claude_code.Found) -> bool:
    return f.origin.get("applies") == "global" and f.origin.get("via") in PERSONAL


def find_sets(found: list[claude_code.Found]) -> list[SkillSet]:
    """Every suite, pack of two or more, and plugin among the skills Claude Code loads."""
    named = [Member(f, claude_code.skill_name(f.path)) for f in found
             if _personal(f) or f.origin.get("via") == "plugin"]     # a project's own skills are in no set
    personal = [m for m in named if _personal(m.found)]
    keys = {m.found.ref: claude_code.real_key(m.found.path) for m in personal}
    leads: dict[str, list[Member]] = {}
    for m in personal:
        holders = [o for o in personal if o is not m and keys[m.found.ref] != keys[o.found.ref]
                   and claude_code._inside(keys[m.found.ref], keys[o.found.ref])]
        if holders:     # the nearest one leads it
            leads.setdefault(max(holders, key=lambda o: len(keys[o.found.ref])).found.ref, []).append(m)
    out = [SkillSet(SUITE, m.name, m, tuple(sorted(leads[m.found.ref], key=lambda x: x.name.lower())))
           for m in personal if m.found.ref in leads]
    in_suite = {x.found.ref for s in out for x in s.everyone()}
    packs: dict[str, list[Member]] = {}
    for m in personal:
        if m.found.origin.get("via") == "pack" and m.found.origin.get("repo") and m.found.ref not in in_suite:
            packs.setdefault(m.found.origin["repo"], []).append(m)
    out += [SkillSet(PACK, repo, None, tuple(sorted(ms, key=lambda x: x.name.lower())))
            for repo, ms in sorted(packs.items()) if len(ms) > 1]
    plugins: dict[str, list[Member]] = {}
    for m in named:
        if m.found.origin.get("via") == "plugin":
            plugins.setdefault(m.found.origin.get("plugin", ""), []).append(m)
    out += [SkillSet(PLUGIN, pid.split("@")[0], None, tuple(sorted(ms, key=lambda x: x.name.lower())), pid)
            for pid, ms in sorted(plugins.items()) if pid]
    return out


def set_of(sets: list[SkillSet], ref: str) -> SkillSet | None:
    return next((s for s in sets if any(m.found.ref == ref for m in s.everyone())), None)


def summary(s: SkillSet) -> dict:
    """What the Skills page shows of a skill's set."""
    return {"kind": s.kind, "title": s.title, "lead": s.lead.name if s.lead else None,
            "plugin": s.plugin, "count": len(s.everyone())}


def _listed(names: list[str]) -> str:
    return ", ".join(names)


class SetSwitch:
    def __init__(self, log: SwitchLog, user_home: Path, skills: SkillSwitch, plugins: PluginSwitch) -> None:
        self.log = log
        self.home = user_home
        self.skills = skills
        self.plugins = plugins
        self._kept: tuple[float, list[SkillSet]] | None = None

    def _sets(self, fresh: bool) -> list[SkillSet]:
        """Every set. Finding the skills takes a second or more (each folder's real path is asked for), and the
        preview is asked for on every tick, so while choosing the sets read in the last KEEP seconds are reused.
        Saving always reads them fresh; the settings themselves are read fresh every time."""
        now = time.monotonic()
        if fresh or self._kept is None or now - self._kept[0] > KEEP:
            self._kept = (now, find_sets(claude_code.find_skills(self.home)))
        return self._kept[1]

    def _set(self, ref: str, fresh: bool = False) -> SkillSet:
        found = set_of(self._sets(fresh), ref)
        if found is None:
            raise ApiError("This skill is not part of a suite, a skill pack of two or more, or a plugin.")
        return found

    # ------------------------------------------------------------------ suites and packs
    @staticmethod
    def _placement(snap: switches.Snapshot, name: str) -> tuple:
        """Where a skill is: its state everywhere, then in each project Claude Code knows."""
        return (state_of(snap.value(snap.user, switches.SKILLS, name)),
                *(state_of(snap.effective(p, switches.SKILLS, name)) for p in snap.projects))

    def _split(self, s: SkillSet, snap: switches.Snapshot) -> tuple[Member, list[Member], list[Member]]:
        """The skill whose setting is the set's, the others set the same way, and those set another way."""
        places = {m.name: self._placement(snap, m.name) for m in s.everyone()}
        if s.lead:
            rep = s.lead
        else:
            counts = Counter(places[m.name] for m in s.members)
            top = max(counts.values())
            rep = next(m for m in s.members if counts[places[m.name]] == top)
        same = [m for m in s.members if m is not rep and places[m.name] == places[rep.name]]
        other = [m for m in s.members if m is not rep and places[m.name] != places[rep.name]]
        return rep, same, other

    def _skills_where(self, s: SkillSet) -> dict:
        snap = self.skills.snapshot()
        rep, same, _ = self._split(s, snap)
        where = self.skills.where(rep.row())
        moving = {m.name for m in [rep, *same]}
        members = [{"ref": m.found.ref, "name": m.name, "follows": m.name in moving} for m in s.members]
        names = {m.name for m in s.everyone()}
        changes = [c for n in sorted(names) for c in self.log.for_name(switches.SKILLS, n)
                   if (c.get("batch") or "").startswith(SET_BATCH + "_")]
        # What the set is everywhere: the panel starts there when it is off in some places and user-only in others.
        start = state_of(snap.value(snap.user, switches.SKILLS, rep.name))
        return {**where, "user_only": True, "own_project": "", "members": members,
                "start_rest": start if start in RESTS else OFF,
                "changes": sorted(changes, key=lambda c: c["at"], reverse=True)}

    def _skills_plan(self, s: SkillSet, base: str, except_in: list[str], rest: str) -> dict:
        snap = self.skills.snapshot()
        rep, same, other = self._split(s, snap)
        writes: dict[str, list[dict]] = {}
        for m in [rep, *same]:
            try:
                writes[m.name] = self.skills.plan_set(m.row(), base, except_in, [], rest, snap)["writes"]
            except ApiError as e:
                already = "already set that way" in str(e)
                if m is rep and already:
                    raise ApiError(f"{s.title} is already set that way.") from e
                if not already:
                    raise
        moving = [m.name for m in same]
        what = s.lead.name if s.lead else f"The {s.title} pack's skills"
        texts = [self._choice_text(what, base, except_in, rest)]
        if s.lead and moving:
            texts.append(f"Set the same way as {s.lead.name}, these move with it: {_listed(moving)}.")
        elif not s.lead:
            texts.append(f"Set the same way as most of the pack, these move: {_listed([rep.name, *moving])}.")
        notes = []
        if other:
            notes.append(f"Each of these keeps its own setting, because it is set another way: "
                         f"{_listed([m.name for m in other])}.")
            target = self._target(snap, base, except_in, rest)
            matching = [m.name for m in other if self._placement(snap, m.name) == target]
            if matching:
                notes.append(f"After this, {_listed(matching)} will be set the same way as the set, so they move "
                             "with it from then on.")
        notes += [BY_NAME, REOPEN, UNDO]
        if any(w["project"] is not None and w["value"] is not None for ws in writes.values() for w in ws):
            notes.append("Where a project's git repo doesn't ignore settings.local.json yet, skillcheck tells git on "
                         "this computer alone to ignore it (.git/info/exclude). Nothing committed changes.")
        return {"writes": writes, "texts": texts, "notes": notes}

    @staticmethod
    def _target(snap: switches.Snapshot, base: str, except_in: list[str], rest: str) -> tuple:
        keys = {claude_code.project_key(Path(p)) for p in except_in}
        off = rest if rest in RESTS else OFF
        everywhere = ON if base == ON else off
        return (everywhere, *(ON if (base == ON) != (claude_code.project_key(p) in keys) else off
                              for p in snap.projects))

    @staticmethod
    def _choice_text(what: str, base: str, except_in: list[str], rest: str) -> str:
        labels = ", ".join(sorted(claude_code.project_labels([Path(p) for p in except_in]).values(), key=str.lower))
        if not except_in:
            return f"{what} will be {WORDS[ON if base == ON else rest]} everywhere."
        if base == ON:
            return f"{what} will be on everywhere except {labels}, where it will be {WORDS[rest]}."
        return f"{what} will be on only in {labels}, and {WORDS[rest]} everywhere else."

    def _skills_apply(self, job, plan: dict) -> list[dict]:
        for text in plan["texts"]:
            job.step(text)
        batch = new_id(SET_BATCH)
        rows: list[dict] = []
        texts = list(plan["texts"])
        try:
            for name, writes in plan["writes"].items():
                for w in writes:
                    if w["project"] is not None and w["value"] is not None:
                        try:
                            done = switches.keep_out_of_git(w["project"])
                        except OSError as e:
                            raise ApiError(f"Couldn't tell git to ignore the local settings file: {e}") from e
                        texts += [done] if done else []
                    rows.append(self.log.write(switches.SKILLS, name, w["file"], w["project"], w["value"],
                                               w["expect"], texts, batch))
        except ApiError as failed:
            self._put_back(rows, failed)
            raise
        return rows

    def _put_back(self, rows: list[dict], failed: ApiError) -> None:
        if not rows:
            return
        try:
            self.log.undo(rows[0]["id"])
        except ApiError as stuck:
            raise ApiError(f"{failed} The part already written couldn't be put back: {stuck}") from failed

    # ------------------------------------------------------------------ plugins
    def _plugin(self, s: SkillSet) -> claude_code.Plugin:
        return self.plugins._find(s.plugin)

    def _plugin_where(self, s: SkillSet) -> dict:
        p = self._plugin(s)
        snap = self.skills.snapshot()
        members = [{"ref": m.found.ref, "name": m.name, "follows": True} for m in s.members]
        common = {"rest": OFF, "start_rest": OFF, "user_only": False, "members": members,
                  "changes": self.log.for_name(switches.PLUGINS, p.id)}
        if p.project is not None:
            on = PluginSwitch._on(snap, p, p.project)
            return {**common, "base": ON if on else OFF, "except_in": [], "projects": [],
                    "own_project": str(p.project)}
        on = PluginSwitch._on(snap, p, None)
        differ = [str(q) for q in snap.projects if PluginSwitch._on(snap, p, q) != on]
        return {**common, "base": ON if on else OFF, "except_in": differ,
                "projects": claude_code.project_choices(self.home), "own_project": ""}

    def _plugin_plan(self, s: SkillSet, base: str, except_in: list[str], rest: str) -> dict:
        if rest != OFF:
            raise ApiError("Claude Code has no user-only for a plugin: its skills are on or off with it.")
        p = self._plugin(s)
        snap = self.skills.snapshot()
        known = snap.projects
        picked = [next((q for q in known if same_key(q, x)), None) for x in except_in]
        if None in picked:
            raise ApiError("Pick one of the projects Claude Code has opened.")
        keys = {claude_code.project_key(q) for q in picked if q is not None}
        calls: list[tuple[bool, Path | None]] = []
        if p.project is not None:
            want = (base == ON) != bool(keys)
            if PluginSwitch._on(snap, p, p.project) != want:
                calls.append((want, p.project))
            places = []
            user_after = None
        else:
            user_after = base == ON
            if PluginSwitch._on(snap, p, None) != user_after:
                calls.append((user_after, None))
            places = known
        for q in places:
            want = (base == ON) != (claude_code.project_key(q) in keys)
            if self._plugin_after(snap, p, q, user_after) != want:
                calls.append((want, q))
        if not calls:
            raise ApiError(f"{s.plugin} is already set that way.")
        for _, q in calls:
            try:
                switches.read(self._file(q))
            except switches.SettingsError as e:
                raise ApiError(str(e)) from e
        what = f"The plugin {s.plugin}"
        texts = [self._choice_text(what, base, [str(q) for q in picked if q is not None], OFF)
                 if p.project is None else f"{what} will be {'on' if calls[0][0] else 'off'} in "
                                           f"{claude_code.project_label(p.project)}."]
        texts += [f"Claude Code's own command turns it {'on' if on else 'off'} "
                  + ("everywhere (your own settings)." if q is None else f"in {claude_code.project_label(q)}.")
                  for on, q in calls]
        texts.append(f"All {len(s.members)} of its skills move with it: {_listed([m.name for m in s.members])}.")
        notes = [REOPEN, UNDO] + ([SYNCED_WARNING] if p.synced else [])
        if any(q is not None for _, q in calls):
            notes.append("Where a project's git repo doesn't ignore settings.local.json yet, skillcheck tells git on "
                         "this computer alone to ignore it (.git/info/exclude). Nothing committed changes.")
        return {"plugin": p, "calls": calls, "texts": texts, "notes": notes}

    def _file(self, q: Path | None) -> Path:
        """The file Claude Code's plugin command writes: the user's own settings, or a project's local file."""
        return switches.user_file(self.home) if q is None else switches.project_files(q)[1]

    @staticmethod
    def _plugin_after(snap: switches.Snapshot, p: claude_code.Plugin, q: Path, user_after: bool | None) -> bool:
        """Whether the plugin is on in project `q` once the user's own setting is `user_after`."""
        for f in reversed(switches.project_files(q)):
            value = snap.value(f, switches.PLUGINS, p.id)
            if value is not None:
                return value is True
        return PluginSwitch._on(snap, p, q) if user_after is None else user_after

    def _plugin_apply(self, job, plan: dict) -> list[dict]:
        p = plan["plugin"]
        for text in plan["texts"]:
            job.step(text)
        batch = new_id(SET_BATCH)
        rows: list[dict] = []
        texts = list(plan["texts"])
        try:
            for on, q in plan["calls"]:
                file = self._file(q)
                before = switches.entry(file, switches.PLUGINS, p.id)
                if q is not None:
                    done = switches.keep_out_of_git(q)
                    texts += [done] if done else []
                code, out = self.plugins.cli(["plugin", "enable" if on else "disable", p.id, "--scope",
                                              "user" if q is None else "local", "--json"], q or self.home)
                if code != 0 or out.get("outcome", "ok") != "ok":
                    raise ApiError(f"Claude Code didn't switch {p.id}: {out.get('message') or 'no reason given'}")
                after = switches.entry(file, switches.PLUGINS, p.id)
                rows.append(self.log.record(switches.PLUGINS, p.id, file, q, before, after, texts, batch))
        except ApiError as failed:
            self._put_back(rows, failed)
            raise
        except OSError as e:
            failed = ApiError(f"Couldn't tell git to ignore the local settings file: {e}")
            self._put_back(rows, failed)
            raise failed from e
        return rows

    # ------------------------------------------------------------------ what the engine answers
    def where(self, ref: str) -> dict:
        s = self._set(ref, fresh=True)      # opening the panel reads the sets anew
        where = self._plugin_where(s) if s.kind == PLUGIN else self._skills_where(s)
        return {**where, **summary(s)}

    def _plan(self, s: SkillSet, base: str, except_in: list[str], rest: str) -> dict:
        if base not in TURNS or rest not in RESTS:
            raise ApiError("base must be on or off, and rest off or user")
        return (self._plugin_plan if s.kind == PLUGIN else self._skills_plan)(s, base, except_in, rest)

    def preview(self, ref: str, base: str, except_in: list[str], rest: str = OFF) -> dict:
        out = {"ref": ref, "base": base, "except_in": except_in, "rest": rest}
        try:
            plan = self._plan(self._set(ref), base, except_in, rest)
        except ApiError as e:
            return {**out, "allowed": False, "reason": str(e), "steps": [], "notes": []}
        return {**out, "allowed": True, "reason": "", "steps": plan["texts"], "notes": plan["notes"]}

    def apply(self, job, ref: str, base: str, except_in: list[str], rest: str = OFF) -> list[dict]:
        s = self._set(ref, fresh=True)
        plan = self._plan(s, base, except_in, rest)
        return self._plugin_apply(job, plan) if s.kind == PLUGIN else self._skills_apply(job, plan)

    def names(self, ref: str) -> tuple[SkillSet, list[str]]:
        """The set and the names of its skills, for telling the pages what changed."""
        s = self._set(ref)
        return s, [m.name for m in s.everyone()]
