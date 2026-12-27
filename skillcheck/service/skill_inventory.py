"""What the Skills page shows: every skill Claude Code loads on this computer now, read live from its folders, with
what skillcheck knows about each one. That is its copy on the Workflow board (the last check and how often it ran),
its on/off switch, and whether skillcheck installed it. Read-only: nothing here writes a file or the store."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Callable

from .. import claude_code, skill_listing
from ..session_logs import project_of
from ..skill_listing import CUT, FULL, NAME_ONLY, Listing, Listings
from ..targets import parse_frontmatter
from .set_switch import find_sets, summary
from .store import Store
from .skill_switch import USER
from .switch_api import SwitchApi
from .usage import NOT_IMPORTED, Usage

# a claude.ai connector's skills are listed under the connector's id, which is a UUID
CONNECTOR_SKILL = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}:", re.IGNORECASE)
DESCRIPTION_CAP = 300   # the list stays small; the skill's own page has the whole text


def _frontmatter(folder: Path) -> dict:
    try:
        return parse_frontmatter((folder / "SKILL.md").read_text(encoding="utf-8", errors="replace"))[0]
    except OSError:
        return {}


def _name(fm: dict, folder: Path) -> str:
    return str(fm.get("name") or folder.name)


def _listed_names(name: str, folder: Path, origin: dict) -> list[str]:
    """What Claude Code may call the skill in the list it shows Claude."""
    names = list(dict.fromkeys([folder.name, name]))
    if origin.get("via") == "plugin":
        return [f"{origin.get('plugin', '').split('@')[0]}:{n}" for n in names]
    return [f"anthropic-skills:{n}" for n in names] if origin.get("via") == "claude_ai" else names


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
        self.listings = Listings(user_home / ".claude" / "projects")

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
        listing = self.listings.newest()
        sets: dict[str, dict] = {}
        for s in find_sets(found):      # the first set a skill is in, as switching it finds (set_of)
            for m in s.everyone():
                sets.setdefault(m.found.ref, summary(s))
        skills = []
        for f in found:
            row = board.get(f.ref)
            fm = _frontmatter(f.path)
            name, description = (row["name"], row["description"]) if row else (
                _name(fm, f.path), " ".join(str(fm.get("description") or "").split()))
            o = f.origin
            project = Path(o["project"]) if o.get("project") else None
            plugin = plugin_states.get(o.get("plugin", "")) if o.get("via") == "plugin" else None
            check = self.latest_check(row["id"]) if row else None
            install = installs.get(_key(f.path))
            switch = self.switches.info({"origin_type": claude_code.SOURCE, "name": name, "origin": o}, snap)
            # A user-only skill is as good as one hidden by its own file: Claude reads nothing of it.
            user_only = bool(switch) and switch["state"] == USER and not switch["on_in"]
            skills.append({
                "ref": f.ref, "name": name, "description": description[:DESCRIPTION_CAP],
                "tokens": 0 if user_only else skill_listing.tokens(name, fm),
                "hidden": user_only or skill_listing.hidden(fm), "path": str(f.path),
                "listed": self._listed(listing, name, f.path, o),
                "applies": o.get("applies", ""), "via": o.get("via", ""), "plugin": o.get("plugin", ""),
                "repo": o.get("repo", ""), "linked_from": o.get("linked_from", ""),
                "project": str(project or ""),
                "project_name": (labels.get(project) or claude_code.project_label(project)) if project else "",
                "switch": switch, "set": sets.get(f.ref),
                "plugin_on": plugin[0] if plugin else None, "plugin_differs": plugin[1] if plugin else [],
                "board_id": row["id"] if row else None,
                "verdict": (check or {}).get("verdict") or None, "checked_at": (check or {}).get("finished_at"),
                "usage": runs.get(row["id"] if row else NOT_IMPORTED + f.ref),
                "install": {"id": install["id"], "installed_at": install["installed_at"],
                            "verdict": install["verdict"]} if install else None,
            })
            if self.made_by:
                skills[-1]["made"] = self.made_by(skills[-1])
        return {"skills": skills, "folder": str(self.home / ".claude" / "skills"), "projects": len(snap.projects),
                "listing": self._summary(listing, labels)}

    @staticmethod
    def _listed(listing: Listing | None, name: str, folder: Path, origin: dict) -> str:
        """How much of the skill the newest chat's list showed Claude; '' when it wasn't in that list."""
        if not listing or (origin.get("project") and _key(origin["project"]) != _key(project_of(listing.cwd))):
            return ""
        return next((s for n in _listed_names(name, folder, origin) if (s := listing.skills.get(n))), "")

    @staticmethod
    def _summary(listing: Listing | None, labels: dict[Path, str]) -> dict | None:
        if not listing:
            return None
        project = Path(project_of(listing.cwd))
        states = list(listing.skills.values())
        return {"seen_at": listing.seen_at, "project_name": labels.get(project) or claude_code.project_label(project),
                "tokens": round(listing.size / 4),
                "skills": len(states), "full": states.count(FULL), "cut": states.count(CUT),
                "name_only": states.count(NAME_ONLY),
                "connector": sum(bool(CONNECTOR_SKILL.match(name)) for name in listing.skills)}

    def _board(self) -> dict[str, dict]:
        """The board's copy of each Claude Code skill, by where it was found (the newest if imported twice)."""
        rows = self.store.all("SELECT * FROM skills WHERE origin_type = ? ORDER BY updated_at", claude_code.SOURCE)
        return {r["origin_ref"]: r for r in rows}
