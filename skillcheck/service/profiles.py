"""Profiles: named sets of switches (skills, plugins, tool servers on or off, and skills user-only) for one place,
everywhere or one project.

A profile is skillcheck's own record of what you want; the settings files stay the truth for what is on now. Saving
one from what is on now ("capture") takes every switch that can be made at that place. Applying one changes only the
switches that differ, each through its own switch with the same checks as on its page, and all under one batch in
the change log: one Undo puts every one back. If one fails part way, the ones already made are put back first.
"""
from __future__ import annotations

from pathlib import Path

from .. import claude_code, switches
from .. import mcp_servers as m
from .mcp_switch import McpSwitch
from .plugin_switch import PluginSwitch
from .protocol import ApiError
from .skill_switch import EVERYWHERE, OFF, ON, USER, WORDS, SkillSwitch, same_key, state_of
from .store import Store, new_id, now
from .switch_log import SwitchLog

KINDS = ("skill", "server", "plugin")      # the order a profile is applied in: the plugin command is slowest
KIND_WORDS = {"skill": "skill", "server": "MCP server", "plugin": "plugin"}
MIXED = "mixed"
BAD_ITEM = "Each switch in a profile is a kind, a name, and on or off; only a skill can be user-only."


def _turn(it: dict) -> str:
    """The state a saved switch asks for."""
    return ON if it["on"] else USER if it.get("user_only") else OFF


def _item(kind: str, name: str, turn: str) -> dict:
    return {"kind": kind, "name": name, "on": turn == ON, "user_only": turn == USER}


class Profiles:
    def __init__(self, store: Store, jobs, log: SwitchLog, skills: SkillSwitch, plugins: PluginSwitch,
                 servers: McpSwitch, user_home: Path, rows) -> None:
        self.store = store
        self.jobs = jobs
        self.log = log
        self.skills = skills
        self.plugins = plugins
        self.servers = servers
        self.home = user_home
        self.rows = rows

    # ------------------------------------------------------------------ reading
    def list(self) -> dict:
        projects = claude_code.projects(self.home)
        labels = claude_code.project_labels(projects)
        return {"profiles": [self._summary(p) for p in self._all()],
                "projects": sorted(({"path": str(p), "name": labels[p]} for p in projects),
                                   key=lambda x: x["name"].casefold())}

    def get(self, profile_id: str) -> dict:
        p = self._one(profile_id)
        now_ = {(i["kind"], i["name"]): i for i in self._switches(p["scope"])}
        items = []
        for it in p["items"]:
            live = now_.get((it["kind"], it["name"]))
            state = live["now"] if live else None
            items.append({**_item(it["kind"], it["name"], _turn(it)), "label": live["label"] if live else it["name"], "now": state,
                          "change": state is not None and state != _turn(it)})
        return {**self._summary(p), "items": items}

    def preview(self, profile_id: str) -> dict:
        """What applying would change: each switch that differs, with its steps, or why it can't be made."""
        view = self.get(profile_id)
        out = []
        for it in sorted((i for i in view["items"] if i["change"]), key=lambda i: KINDS.index(i["kind"])):
            got = self._preview(it, view["scope"])
            out.append({"kind": it["kind"], "name": it["name"], "label": it["label"], "on": it["on"],
                        "user_only": it["user_only"], "allowed": got["allowed"], "reason": got["reason"], "steps": got["steps"]})
        missing = [i["label"] for i in view["items"] if i["now"] is None]
        return {"profile_id": profile_id, "changes": out, "missing": missing}

    # ------------------------------------------------------------------ saving
    def capture(self, name: str, scope: str, kinds: list[str]) -> dict:
        """A new profile holding what is on and off now at the place, for the kinds asked for."""
        scope = self._scope(scope)
        if not kinds or any(k not in KINDS for k in kinds):
            raise ApiError("Pick skills, plugins or MCP servers.")
        found = [i for i in self._switches(scope) if i["kind"] in kinds]
        items = [_item(i["kind"], i["name"], i["now"]) for i in found if i["now"] != MIXED]
        row = self.store.insert("profiles", {"id": new_id("pf"), "name": self._name(name), "scope": scope,
                                             "items": items, "created_at": now(), "updated_at": now()})
        mixed = [i["label"] for i in found if i["now"] == MIXED]
        return {**self.get(row["id"]), "left_out": mixed}

    def update(self, profile_id: str, name: str | None, items: list | None) -> dict:
        p = self._one(profile_id)
        changes: dict = {"updated_at": now()}
        if name is not None:
            if not isinstance(name, str):
                raise ApiError("Give the profile a name of up to 80 characters.")
            changes["name"] = self._name(name, besides=profile_id)
        if items is not None:
            if not isinstance(items, list):
                raise ApiError(BAD_ITEM)
            changes["items"] = _clean(items)
        self.store.update("profiles", p["id"], changes)
        return self.get(profile_id)

    def delete(self, profile_id: str) -> dict:
        p = self._one(profile_id)
        self.store.delete("profiles", p["id"])
        return {"profile_id": profile_id}

    # ------------------------------------------------------------------ applying
    def apply(self, profile_id: str) -> dict:
        p = self._one(profile_id)

        def work(job):
            return self.run(job, p["id"])

        return self.jobs.start("profile", f"Apply the profile {p['name']}", profile_id, work,
                               claims=["switches"]).view()

    def run(self, job, profile_id: str) -> dict:
        """The work of applying, as the job runs it."""
        p = self._one(profile_id)
        plan = self.preview(p["id"])
        todo = [c for c in plan["changes"] if c["allowed"]]
        if not todo:
            raise ApiError("Nothing to change: every switch in this profile is already as it says, or can't be made.")
        batch = new_id("batch")
        for c in todo:
            job.step(f"Make the {KIND_WORDS[c['kind']]} {c['label']} {WORDS[_turn(c)]}")
            try:
                self._switch(job, c, p["scope"], batch)
            except ApiError as e:
                try:
                    self._put_back(batch)
                except ApiError as stuck:
                    raise ApiError(f"{c['label']}: {e} The switches this profile had already made couldn't be put "
                                   f"back: {stuck} Undo them from the MCP servers, Skills or Plugins page.") from e
                raise ApiError(f"{c['label']}: {e} Every switch this profile had made was put back.") from e
        self.store.update("profiles", p["id"], {"applied_at": now(), "last_batch": batch})
        skipped = [{"label": c["label"], "reason": c["reason"]} for c in plan["changes"] if not c["allowed"]]
        return {"batch": batch, "changed": len(todo), "skipped": skipped,
                "text": f"Applied {p['name']}: {len(todo)} {'switch' if len(todo) == 1 else 'switches'} changed"}

    def undo(self, batch: str) -> dict:
        """Put back every switch one apply made. Returns no settings values."""
        row = self.store.one("SELECT id FROM switch_changes WHERE batch = ? AND undone_at IS NULL", batch)
        if not row:
            raise ApiError("There is no such change to undo.")
        self.log.undo(row["id"])
        for p in self.store.all("SELECT id FROM profiles WHERE last_batch = ?", batch):
            self.store.update("profiles", p["id"], {"last_batch": None})
        return {"batch": batch, "text": "Undone"}

    def _put_back(self, batch: str) -> None:
        row = self.store.one("SELECT id FROM switch_changes WHERE batch = ? AND undone_at IS NULL", batch)
        if row:
            self.log.undo(row["id"])

    def _switch(self, job, c: dict, scope: str, batch: str) -> None:
        turn = _turn(c)
        if c["kind"] == "skill":
            rows = self.rows()
            row = self._skill_row(rows, c["name"], scope)
            self.skills.apply(job, row, turn, scope, rows, batch)
        elif c["kind"] == "plugin":
            self.plugins.apply(job, c["name"], turn, scope, batch)
        else:
            self.servers.apply(job, c["name"], turn, scope, batch)

    def _preview(self, it: dict, scope: str) -> dict:
        turn = _turn(it)
        if it["kind"] == "skill":
            rows = self.rows()
            return self.skills.preview(self._skill_row(rows, it["name"], scope), turn, scope, rows)
        if it["kind"] == "plugin":
            return self.plugins.preview(it["name"], turn, scope)
        return self.servers.preview(it["name"], turn, scope)

    # ------------------------------------------------------------------ what can be switched, and how it is now
    def _switches(self, scope: str) -> list[dict]:
        """Every switch that can be made at the place, with how it is now: 'on', 'off', 'user' (a skill that is
        user-only) or 'mixed' (a server on in some projects and off in others)."""
        projects = claude_code.projects(self.home)
        project = None if scope == EVERYWHERE else next((p for p in projects if same_key(p, scope)), None)
        if scope != EVERYWHERE and project is None:
            return []
        snap = switches.Snapshot(self.home, projects)
        out = []
        for row in self._skill_rows(scope):
            out.append({"kind": "skill", "name": row["name"], "label": row["name"],
                        "now": state_of(snap.effective(project, switches.SKILLS, row["name"]))})
        for p in claude_code.plugins(self.home):
            if p.project is None or (project is not None and same_key(p.project, project)):
                on = snap.effective(project, switches.PLUGINS, p.id, p.on_by_default()) is True
                out.append({"kind": "plugin", "name": p.id, "label": p.id, "now": "on" if on else "off"})
        inv = m.inventory(self.home)
        targets = list(inv.projects) if project is None else [q for q in inv.projects if same_key(q, project)]
        for s in inv.servers:
            states = [inv.state(s, q) for q in targets]
            states = [x for x in states if x not in (None, m.SHADOWED, m.PLUGIN_OFF)]
            if not states:
                continue
            off = [x in (m.OFF, m.REJECTED) for x in states]
            now_ = "off" if all(off) else "on" if not any(off) else MIXED
            label = s.name if s.scope in ("user", "plugin") else f"{s.name} ({s.scope})"
            out.append({"kind": "server", "name": s.key, "label": label, "now": now_})
        return out

    def _skill_rows(self, scope: str) -> list[dict]:
        """One switchable skill row per name at the place."""
        seen: dict[str, dict] = {}
        for row in self.rows():
            if row["name"] in seen:
                continue
            try:
                self.skills._check(row, scope)
            except ApiError:
                continue
            seen[row["name"]] = row
        return list(seen.values())

    def _skill_row(self, rows: list[dict], name: str, scope: str) -> dict:
        for row in rows:
            if row["name"] == name:
                try:
                    self.skills._check(row, scope)
                except ApiError:
                    continue
                return row
        raise ApiError(f"There is no skill named {name} that can be switched there now.")

    # ------------------------------------------------------------------ small helpers
    def _all(self) -> list[dict]:
        return self.store.all("SELECT * FROM profiles ORDER BY name COLLATE NOCASE")

    def _one(self, profile_id: str) -> dict:
        p = self.store.one("SELECT * FROM profiles WHERE id = ?", profile_id)
        if not p:
            raise ApiError("There is no such profile.")
        return p

    def _summary(self, p: dict) -> dict:
        scope = p["scope"]
        place = "Everywhere" if scope == EVERYWHERE else claude_code.project_label(Path(scope))
        counts = {k: sum(1 for i in p["items"] if i["kind"] == k) for k in KINDS}
        return {"id": p["id"], "name": p["name"], "scope": scope, "place": place, "counts": counts,
                "created_at": p["created_at"], "updated_at": p["updated_at"], "applied_at": p.get("applied_at"),
                "last_batch": p.get("last_batch")}

    def _scope(self, scope: str) -> str:
        if scope == EVERYWHERE:
            return scope
        found = next((p for p in claude_code.projects(self.home) if same_key(p, scope)), None)
        if found is None:
            raise ApiError("Pick everywhere or one of the projects Claude Code has opened.")
        return str(found)

    def _name(self, name: str, besides: str = "") -> str:
        name = " ".join(name.split())
        if not name or len(name) > 80:
            raise ApiError("Give the profile a name of up to 80 characters.")
        if any(p["name"].casefold() == name.casefold() and p["id"] != besides for p in self._all()):
            raise ApiError(f"There is already a profile named {name}.")
        return name


def _clean(items: list) -> list[dict]:
    """Items as the page sends them, checked: each a known kind, a name, and on, off or (a skill) user-only, each listed
    once."""
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for it in items:
        if not (isinstance(it, dict) and it.get("kind") in KINDS and isinstance(it.get("name"), str)
                and it["name"] and isinstance(it.get("on"), bool)):
            raise ApiError(BAD_ITEM)
        user_only = it.get("user_only", False)
        if not isinstance(user_only, bool) or (user_only and (it["on"] or it["kind"] != "skill")):
            raise ApiError(BAD_ITEM)
        if (it["kind"], it["name"]) not in seen:
            seen.add((it["kind"], it["name"]))
            out.append(_item(it["kind"], it["name"], _turn(it)))
    return out
