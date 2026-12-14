"""Install approved stage: copy a checked skill version into the agent's skills folder.

Rules:
- Only a version with a finished check can be installed. PASS installs; REVIEW and INCOMPLETE need the user's
  explicit override; BLOCK never installs.
- Nothing in the skills folder is deleted. A folder already at the target is moved to a backup first, and
  uninstalling moves the app's copy to a backup and puts the previous folder back.
"""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

from .checks import STAGE_FOR_VERDICT, Checks
from .protocol import ApiError
from .settings import Settings
from .store import Store, new_id, now
from .workspace import Workspace, copy_skill, digest
from ..runner import remove_tree

SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
# Windows device names, which can't be used as a folder name with or without an extension.
_RESERVED = re.compile(r"(?i)(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?")


def safe_install_name(name: str) -> bool:
    return bool(SAFE_NAME.fullmatch(name)) and not _RESERVED.fullmatch(name) and not name.endswith(".")


def _exists(path: Path) -> bool:
    return os.path.lexists(path)        # true for a broken symlink too


class Installs:
    def __init__(self, store: Store, workspace: Workspace, checks: Checks, settings: Settings, home: Path) -> None:
        self.store = store
        self.workspace = workspace
        self.checks = checks
        self.settings = settings
        self.backups = home / "backups"

    def root(self) -> Path:
        return Path(self.settings.get("install_root")).expanduser()

    # ------------------------------------------------------------------ queries
    def active_at(self, target: Path) -> dict | None:
        return self.store.one("SELECT * FROM installs WHERE target_path = ? AND removed_at IS NULL "
                              "ORDER BY installed_at DESC LIMIT 1", str(target))

    def list(self) -> dict:
        root = self.root()
        managed = self.store.all(
            "SELECT i.*, s.name AS skill_name, v.number AS version_number FROM installs i "
            "JOIN skills s ON s.id = i.skill_id LEFT JOIN versions v ON v.id = i.version_id "
            "WHERE i.removed_at IS NULL ORDER BY i.installed_at DESC")
        for row in managed:
            target = Path(row["target_path"])
            row["present"] = target.is_dir()
            row["modified"] = row["present"] and digest(target) != row["digest"]
        ours = {Path(r["target_path"]).name for r in managed}
        others = sorted(p.name for p in root.iterdir() if p.is_dir() and p.name not in ours) if root.is_dir() else []
        return {"root": str(root), "managed": managed, "others": others}

    def preview(self, version_id: str) -> dict:
        """What installing this version would do, and whether it is allowed."""
        version = self.workspace.version(version_id)
        source = self.workspace.version_dir(version)
        name = source.name
        target = self.root() / name
        check = self.checks.latest_for_version(version_id)
        verdict = check["verdict"] if check else ""
        origin = self.workspace.skill(version["skill_id"])["origin"] or {}
        if origin.get("via") == "plugin":
            allowed, reason = "no", (f"This skill comes from the plugin {origin.get('plugin', '')}, and the plugin "
                                     "installs it. A copy in your skills folder would load beside it.")
        elif origin.get("via") == "claude_ai":
            allowed, reason = "no", ("This skill is synced from your Claude.ai account, so change it there. A copy "
                                     "in your skills folder would load beside the synced one.")
        elif origin.get("applies") == "project":
            allowed, reason = "no", ("This skill belongs to the project at "
                                     f"{origin.get('project', '')}; installing it into your skills folder would "
                                     "load it in every project.")
        elif not safe_install_name(name):
            allowed, reason = "no", f"The skill folder name {name!r} isn't safe to install"
        elif not check:
            allowed, reason = "no", "Check this version before installing it"
        elif not source.is_dir():
            allowed, reason = "no", "This version's files are missing from the workspace"
        elif digest(source) != version["digest"]:
            allowed, reason = "no", ("This version's files changed after it was checked, so its verdict no longer "
                                     "covers them. Install another version.")
        elif verdict == "BLOCK":
            allowed, reason = "no", "Blocked skills are never installed"
        elif verdict == "PASS":
            allowed, reason = "yes", ""
        else:
            allowed, reason = "override", f"The verdict is {verdict}: install only if you have read the report"
        existing = _exists(target)
        ours = self.active_at(target) if existing else None
        return {"version_id": version_id, "name": name, "target_path": str(target), "verdict": verdict,
                "allowed": allowed, "reason": reason, "exists": existing, "replaces_install": ours,
                "replaces_other": existing and not ours,
                "changes": self._changes(source, target) if existing and target.is_dir() else None}

    @staticmethod
    def _changes(source: Path, target: Path) -> dict:
        def files(root: Path) -> dict[str, bytes]:
            return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*")
                    if p.is_file() and not p.is_symlink()}
        new, old = files(source), files(target)
        return {"added": sorted(set(new) - set(old)), "removed": sorted(set(old) - set(new)),
                "changed": sorted(k for k in set(new) & set(old) if new[k] != old[k])}

    # ------------------------------------------------------------------ actions
    def install(self, version_id: str, override: bool = False) -> dict:
        """Copy a checked version into the install root. Whatever is there is moved to backups first; if it was
        one of our installs, the new install records that it replaced it, so uninstalling undoes one step."""
        plan = self.preview(version_id)
        if plan["allowed"] == "no" or (plan["allowed"] == "override" and not override):
            raise ApiError(plan["reason"])
        version = self.workspace.version(version_id)
        target = Path(plan["target_path"])
        replaced = plan["replaces_install"]
        install_id = new_id("in")
        backup = ""
        if plan["exists"]:
            backup_dir = self.backups / install_id
            backup_dir.mkdir(parents=True)
            shutil.move(str(target), str(backup_dir / target.name))
            backup = str(backup_dir / target.name)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            target.mkdir()
        except FileExistsError:
            # Something else put a folder there after the preview. It isn't ours, so it stays as it is.
            kept = f"; what was there before is in {backup}" if backup else ""
            raise ApiError(f"{target} appeared during the install and was left alone{kept}") from None
        try:
            copy_skill(self.workspace.version_dir(version), target, claimed=True)
            if digest(target) != version["digest"]:
                raise ApiError("The files changed during the install, so nothing was installed")
        except BaseException as e:
            # Our own half-written copy goes; whatever was there before comes back.
            if not remove_tree(target):
                kept = f" Your own folder is safe in {backup}." if backup else ""
                raise ApiError(f"The install failed, and its partial copy at {target} could not be removed.{kept}") \
                    from e
            if backup:
                shutil.move(backup, str(target))
            raise
        if replaced:
            self.store.update("installs", replaced["id"], {"removed_at": now()})
        row = self.store.insert("installs", {"id": install_id, "skill_id": version["skill_id"],
                                             "version_id": version_id, "target_path": str(target),
                                             "backup_path": backup, "verdict": plan["verdict"],
                                             "digest": digest(target), "installed_at": now(),
                                             "replaces_id": replaced["id"] if replaced else None})
        self.store.update("skills", version["skill_id"], {"stage": "installed", "updated_at": now()})
        return row

    def uninstall(self, install_id: str) -> dict:
        """Undo one install: move our copy to backups and put back what it replaced. If that was an earlier
        install of ours, it becomes the active install again, still holding the way back to what came before."""
        row = self.store.one("SELECT * FROM installs WHERE id = ?", install_id)
        if not row or row["removed_at"]:
            raise ApiError("That install isn't active")
        target = Path(row["target_path"])
        removed_to = ""
        if _exists(target):
            dest = self.backups / f"{install_id}-uninstalled"
            dest.mkdir(parents=True, exist_ok=True)
            shutil.move(str(target), str(dest / target.name))
            removed_to = str(dest / target.name)
        restored = ""
        if row["backup_path"] and _exists(Path(row["backup_path"])):
            shutil.move(row["backup_path"], str(target))
            restored = str(target)
        self.store.update("installs", install_id, {"removed_at": now()})
        previous = self.store.one("SELECT * FROM installs WHERE id = ?", row["replaces_id"]) \
            if row["replaces_id"] and restored else None
        if previous:
            self.store.update("installs", previous["id"], {"removed_at": None})
            self.store.update("skills", previous["skill_id"], {"stage": "installed", "updated_at": now()})
        if not previous or previous["skill_id"] != row["skill_id"]:
            check = self.checks.latest_for_version(row["version_id"])
            stage = STAGE_FOR_VERDICT.get(check["verdict"], "needs_review") if check else "imported"
            self.store.update("skills", row["skill_id"], {"stage": stage, "updated_at": now()})
        return {"uninstalled": install_id, "moved_to": removed_to, "restored": restored,
                "reactivated": previous["id"] if previous else ""}

    def holds_a_way_back(self, skill_id: str) -> bool:
        """Whether any install of this skill is active, or could become active again by undoing later installs.
        Removing such a skill would drop the record of where the folder it replaced was backed up."""
        row = self.store.one(
            "WITH RECURSIVE chain(id, replaces_id) AS ("
            " SELECT id, replaces_id FROM installs WHERE removed_at IS NULL"
            " UNION SELECT i.id, i.replaces_id FROM installs i JOIN chain c ON i.id = c.replaces_id)"
            " SELECT COUNT(*) AS n FROM installs WHERE skill_id = ? AND id IN (SELECT id FROM chain)", skill_id)
        return bool(row and row["n"])
