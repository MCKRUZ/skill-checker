"""What the Skills page shows: every skill Claude Code loads on this computer now, read live from its folders, with
what skillcheck knows about each one. That is its copy on the Workflow board (the last check and how often it ran),
its on/off switch, and whether skillcheck installed it. Read-only: nothing here writes a file or the store."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

from .. import claude_code
from ..targets import parse_frontmatter
from .store import Store
from .switch_api import SwitchApi
from .usage import NOT_IMPORTED, Usage

DESCRIPTION_CAP = 300   # the list stays small; the skill's own page has the whole text


def skill_meta(folder: Path) -> tuple[str, str]:
    """The skill's name and description, as the board's import reads them (targets.load_skill)."""
    try:
        fm, _ = parse_frontmatter((folder / "SKILL.md").read_text(encoding="utf-8", errors="replace"))
    except OSError:
        fm = {}
    return str(fm.get("name") or folder.name), " ".join(str(fm.get("description") or "").split())


def _key(path: str | Path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


class SkillInventory:
    def __init__(self, store: Store, switch_api: SwitchApi, usage: Usage,
                 latest_check: Callable[[str], dict | None], user_home: Path,
                 made_by: Callable[[dict], dict] | None = None) -> None:
        self.store = store
        self.made_by = made_by
        self.switches = switch_api
        self.usage = usage
        self.latest_check = latest_check
        self.home = user_home

    def list(self) -> dict:
        found = claude_code.find_skills(self.home)
        snap = self.switches.snapshot()
        labels = claude_code.project_labels(snap.projects)
        board = self._board()
        runs = self.usage.by_skill(list(board.values()))
        installs = {_key(r["target_path"]): r for r in self.store.all(
            "SELECT * FROM installs WHERE removed_at IS NULL ORDER BY installed_at")}
        plugins = {p.id: p for p in claude_code.plugins(self.home)}
        plugin_states = {pid: self.switches.plugins.state(snap, p, labels) for pid, p in plugins.items()}
        skills = []
        for f in found:
            row = board.get(f.ref)
            name, description = (row["name"], row["description"]) if row else skill_meta(f.path)
            o = f.origin
            project = Path(o["project"]) if o.get("project") else None
            plugin = plugin_states.get(o.get("plugin", "")) if o.get("via") == "plugin" else None
            check = self.latest_check(row["id"]) if row else None
            install = installs.get(_key(f.path))
            skills.append({
                "ref": f.ref, "name": name, "description": description[:DESCRIPTION_CAP],
                "tokens": round((len(name) + len(description)) / 4), "path": str(f.path),
                "applies": o.get("applies", ""), "via": o.get("via", ""), "plugin": o.get("plugin", ""),
                "repo": o.get("repo", ""), "linked_from": o.get("linked_from", ""),
                "project": str(project or ""),
                "project_name": (labels.get(project) or claude_code.project_label(project)) if project else "",
                "switch": self.switches.info({"origin_type": claude_code.SOURCE, "name": name, "origin": o}, snap),
                "plugin_on": plugin[0] if plugin else None, "plugin_differs": plugin[1] if plugin else [],
                "board_id": row["id"] if row else None,
                "verdict": (check or {}).get("verdict") or None, "checked_at": (check or {}).get("finished_at"),
                "usage": runs.get(row["id"] if row else NOT_IMPORTED + f.ref),
                "install": {"id": install["id"], "installed_at": install["installed_at"],
                            "verdict": install["verdict"]} if install else None,
            })
            if self.made_by:
                skills[-1]["made"] = self.made_by(skills[-1])
        return {"skills": skills, "folder": str(self.home / ".claude" / "skills"), "projects": len(snap.projects)}

    def _board(self) -> dict[str, dict]:
        """The board's copy of each Claude Code skill, by where it was found (the newest if imported twice)."""
        rows = self.store.all("SELECT * FROM skills WHERE origin_type = ? ORDER BY updated_at", claude_code.SOURCE)
        return {r["origin_ref"]: r for r in rows}
