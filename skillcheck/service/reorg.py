"""Retire a global skill, or move it into one project, with a preview first and an undo after.

Only skills in the personal folder (~/.claude/skills) are changed here, and only Claude Code's entry for them: a
pack skill's copy in ~/.agents/skills serves other tools too and is never touched. The plan is made from the
folder as it is now, not from the labels stored at import. The skill keeps its row, so its checks, versions and
usage history follow it."""
from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path

from .. import claude_code, reorg_ops
from ..runner import is_link
from .installs import Installs
from .protocol import ApiError
from .store import Store, new_id, now
from .workspace import Workspace

ACTIONS = ("retire", "move")
MODES = ("copy", "link")
REOPEN = "Claude Code sessions that are already open keep their old skill list until you restart them."


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class Reorg:
    def __init__(self, store: Store, workspace: Workspace, installs: Installs, user_home: Path,
                 app_home: Path) -> None:
        self.store = store
        self.workspace = workspace
        self.installs = installs
        self.personal = user_home / ".claude" / "skills"
        self.packs = user_home / ".agents" / "skills"
        self.library = user_home / ".claude" / "skill-library"     # own skills moved by link live here
        self.archive = app_home / "archive"
        self.user_home = user_home

    # ------------------------------------------------------------------ what can be changed
    def projects(self) -> list[dict]:
        return [{"path": str(p), "name": p.name} for p in claude_code.projects(self.user_home)]

    def _project(self, project: str | None) -> Path:
        key = claude_code.project_key(Path(project)) if project else ""
        match = next((p for p in claude_code.projects(self.user_home) if claude_code.project_key(p) == key), None)
        if not match:
            raise ApiError("Pick one of the projects Claude Code has opened; skillcheck only moves skills there.")
        return match

    def _locate(self, row: dict) -> dict:
        """Where the skill is now, or why it can't be changed here."""
        o = row["origin"] or {}
        if row["origin_type"] != claude_code.SOURCE:
            raise ApiError("Only skills imported from Claude Code can be retired or moved here.")
        if o.get("via") == "plugin":
            raise ApiError(f"This skill comes from the plugin {o.get('plugin')}. A plugin is switched on or off as a "
                           "whole in Claude Code; one of its skills can't be taken out of it.")
        if o.get("via") == "claude_ai":
            raise ApiError("This skill is synced from your Claude.ai account, so change it in Claude.ai.")
        if o.get("applies") == "project":
            raise ApiError(f"This skill already belongs to the project at {o.get('project')}; only global skills "
                           "are retired or moved here.")
        if o.get("applies") == "retired" and not self.returned(row):
            raise ApiError("This skill is already retired. Undo the retirement to bring it back.")
        entry = self.personal / str(o.get("rel") or "")
        if o.get("applies") not in ("global", "retired") or entry.parent != self.personal:
            raise ApiError("Claude Code doesn't load this skill from your skills folder, so there is nothing to change.")
        if not os.path.lexists(entry):
            raise ApiError(f"It is no longer at {entry}. Import your Claude Code skills again to refresh the board.")
        if self.installs.holds_a_way_back(row["id"]):
            raise ApiError("skillcheck installed this skill. Uninstall it first, so the folder it replaced is put back.")
        if not is_link(entry):
            return {"entry": entry, "link": False}
        target = os.path.realpath(entry)
        return {"entry": entry, "link": True, "target": target, "kind": reorg_ops.link_kind(entry),
                "pack": reorg_ops.same_place(Path(target).parent, self.packs)}

    # ------------------------------------------------------------------ planning
    def _plan(self, row: dict, action: str, project: str | None, mode: str, change_id: str) -> dict:
        if action not in ACTIONS or mode not in MODES:
            raise ApiError("Unknown change")
        loc = self._locate(row)
        entry: Path = loc["entry"]
        notes = [REOPEN]
        if loc["link"] and loc["pack"]:
            notes.append(f"Only Claude Code's link changes. The other tools the skills installer serves still load "
                         f"this skill from {loc['target']}. If the installer puts the link back on an update, the "
                         "board marks the skill.")
        if action == "retire":
            plan = self._retire(entry, loc, change_id)
            after = {"origin": {**row["origin"], "applies": "retired"}, "origin_ref": row["origin_ref"]}
        else:
            dest_project = self._project(project)
            plan = self._move(entry, loc, dest_project, mode, change_id)
            after = self._project_identity(dest_project, entry.name)
            notes.append("The project's git repo will show the new skill folder." if mode == "copy" else
                         "A link works on this computer only: OneDrive doesn't sync links, and other copies of the "
                         "repo won't have the skill.")
        return {**plan, "notes": notes, "after": after,
                "before": {"origin": row["origin"], "origin_ref": row["origin_ref"]}}

    def _retire(self, entry: Path, loc: dict, change_id: str) -> dict:
        if loc["link"]:
            return {"steps": [{"op": "unlink", "src": str(entry), "target": loc["target"], "kind": loc["kind"]}],
                    "texts": [f"Remove the link {entry}. The folder it points at, {loc['target']}, is not touched."]}
        archived = self.archive / change_id / entry.name
        return {"steps": [{"op": "move", "src": str(entry), "dst": str(archived)}],
                "texts": [f"Move {entry} into skillcheck's archive folder, {self.archive}. Undo puts it back."]}

    def _move(self, entry: Path, loc: dict, project: Path, mode: str, change_id: str) -> dict:
        dst = project / ".claude" / "skills" / entry.name
        if os.path.lexists(dst):
            raise ApiError(f"The project already has a skill folder named {entry.name} ({dst}). skillcheck never "
                           "overwrites; rename or remove that one first.")
        source = loc["target"] if loc["link"] else str(entry)
        kind = reorg_ops.new_link_kind()
        if mode == "copy" or loc["link"]:
            # The new place is made first, then Claude Code's global entry goes, the way a retire takes it.
            first = ({"op": "copy", "src": source, "dst": str(dst), "archive": str(self.archive / change_id / "copy")}
                     if mode == "copy" else {"op": "link", "dst": str(dst), "target": source, "kind": kind})
            leave = self._retire(entry, loc, change_id)
            say = f"Copy {source} into {dst}." if mode == "copy" else f"Make {dst} a link to {source}."
            return {"steps": [first, *leave["steps"]], "texts": [say, *leave["texts"]]}
        home = self.library / entry.name
        if os.path.lexists(home):
            raise ApiError(f"The skill library already has a folder named {entry.name} ({home}).")
        return {"steps": [{"op": "move", "src": str(entry), "dst": str(home)},
                          {"op": "link", "dst": str(dst), "target": str(home), "kind": kind}],
                "texts": [f"Move {entry} to the skill library at {home}, which Claude Code doesn't load by itself.",
                          f"Make {dst} a link to it."]}

    @staticmethod
    def _project_identity(project: Path, name: str) -> dict:
        """The origin an import of the project would give the skill, so a later import finds this same row."""
        path = project / ".claude" / "skills" / name
        return {"origin_ref": f"project:{claude_code.project_key(project)}#{name}",
                "origin": {"type": claude_code.SOURCE, "input": claude_code.SOURCE, "rel": name, "path": str(path),
                           "applies": "project", "project": str(project), "via": "project"}}

    # ------------------------------------------------------------------ preview, apply, undo
    def preview(self, skill_id: str, action: str, project: str | None = None, mode: str = "copy") -> dict:
        row = self.workspace.skill(skill_id)
        base = {"skill_id": skill_id, "action": action, "mode": mode, "project": project}
        try:
            plan = self._plan(row, action, project, mode, "preview")
        except ApiError as e:
            return {**base, "allowed": False, "reason": str(e), "steps": [], "notes": []}
        return {**base, "allowed": True, "reason": "", "steps": plan["texts"], "notes": plan["notes"]}

    def apply(self, job, skill_id: str, action: str, project: str | None, mode: str) -> dict:
        row = self.workspace.skill(skill_id)
        change_id = new_id("chg")
        plan = self._plan(row, action, project, mode, change_id)
        for text in plan["texts"]:
            job.step(text)
        try:
            reorg_ops.apply_all(plan["steps"])
        except reorg_ops.StepError as e:
            raise ApiError(str(e)) from e
        change = {"id": change_id, "skill_id": skill_id, "action": action, "mode": mode if action == "move" else "",
                  "project": project or "", "steps": plan["steps"], "texts": plan["texts"],
                  "before": plan["before"], "after": plan["after"], "at": utc_now()}
        self.store.insert("reorg_changes", change)
        self.store.update("skills", skill_id, {**plan["after"], "updated_at": now()})
        return self.store.one("SELECT * FROM reorg_changes WHERE id = ?", change_id)  # type: ignore[return-value]

    def undo(self, job, change_id: str) -> dict:
        change = self.store.one("SELECT * FROM reorg_changes WHERE id = ?", change_id)
        if not change or change["undone_at"]:
            raise ApiError("There is no such change to undo.")
        latest = self.store.one("SELECT id FROM reorg_changes WHERE skill_id = ? AND undone_at IS NULL "
                                "ORDER BY at DESC, rowid DESC LIMIT 1", change["skill_id"])
        if latest and latest["id"] != change_id:
            raise ApiError("Undo this skill's later change first.")
        job.step("Putting the skill back where it was")
        try:
            reorg_ops.undo_all(change["steps"])
        except reorg_ops.StepError as e:
            raise ApiError(str(e)) from e
        self.store.update("skills", change["skill_id"], {**change["before"], "updated_at": now()})
        return self.store.update("reorg_changes", change_id, {"undone_at": utc_now()})  # type: ignore[return-value]

    # ------------------------------------------------------------------ what the board shows
    def for_skill(self, skill_id: str) -> list[dict]:
        return self.store.all("SELECT * FROM reorg_changes WHERE skill_id = ? ORDER BY at DESC, rowid DESC",
                              skill_id)

    def returned(self, row: dict) -> bool:
        """A retired skill that is back in the skills folder: its installer, or a person, put it back."""
        o = row.get("origin") or {}
        return o.get("applies") == "retired" and os.path.lexists(self.personal / str(o.get("rel") or ""))
