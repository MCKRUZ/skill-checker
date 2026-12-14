"""The app's working copies of skills.

Every imported skill is copied into the workspace as version 1. Improvements are new versions beside it, so the
original source (a repo, a local folder, the user's library) is never edited:

    <home>/workspace/<skill_id>/v<n>/<skill-folder>/SKILL.md
"""
from __future__ import annotations

import hashlib
import os
import shutil
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

from ..models import Skill
from ..runner import has_cmd_syntax, is_link
from ..targets import SKIP_DIRS, load_skill, resolve
from .protocol import ApiError
from .store import Store, new_id, now


def app_home() -> Path:
    return Path(os.environ.get("SKILLCHECK_HOME") or Path.home() / ".skillcheck").expanduser()


def walk_skill(src: Path) -> Iterator[tuple[Path, Path, str]]:
    """What a skill contains, as (relative path, path, kind) with kind 'dir', 'file' or 'skipped'. A folder comes
    before its contents. Links (symlinks, junctions) are skipped, not entered, since they could point anywhere on
    the machine; so are names that cmd.exe would read as commands. Copying and hashing both use this, so they
    always agree on what a skill is."""
    pending = [src]
    while pending:
        folder = pending.pop()
        for p in sorted(folder.iterdir()):
            if p.name in SKIP_DIRS:
                continue
            rel = p.relative_to(src)
            if is_link(p) or has_cmd_syntax(p.name):
                yield rel, p, "skipped"
            elif p.is_dir():
                yield rel, p, "dir"
                pending.append(p)
            elif p.is_file():
                yield rel, p, "file"


def digest(folder: Path) -> str:
    """Content hash of a skill folder (relative paths + bytes), used to spot unchanged re-imports."""
    h = hashlib.sha256()
    for rel, p in sorted((rel, p) for rel, p, kind in walk_skill(folder) if kind == "file"):
        h.update(rel.as_posix().encode())
        h.update(b"\0")
        h.update(p.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def copy_skill(src: Path, dest: Path, claimed: bool = False) -> list[str]:
    """Copy a skill folder as `walk_skill` sees it into `dest`, which must not exist yet, so two writers can never
    share it; `claimed` means the caller has just created `dest` itself and it is empty. The paths it skipped are
    returned so the caller can record them."""
    skipped: list[str] = []
    if not claimed:
        dest.mkdir(parents=True, exist_ok=False)
    elif any(dest.iterdir()):
        raise FileExistsError(f"Not an empty folder: {dest}")
    for rel, p, kind in walk_skill(src):
        if kind == "skipped":
            skipped.append(rel.as_posix())
        elif kind == "dir":
            (dest / rel).mkdir()
        else:
            shutil.copy2(p, dest / rel)
    return skipped


def safe_folder_name(name: str) -> str:
    """The folder name with cmd.exe syntax replaced, so skill paths are safe to hand to batch-file tools."""
    return "".join("_" if has_cmd_syntax(c) else c for c in name)


class Workspace:
    def __init__(self, store: Store, home: Path) -> None:
        self.store = store
        self.root = home / "workspace"
        self._import_lock = threading.Lock()
        self.root.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ queries
    def version_dir(self, version: dict) -> Path:
        return Path(version["path"])

    def version(self, version_id: str) -> dict:
        v = self.store.one("SELECT * FROM versions WHERE id = ?", version_id)
        if not v:
            raise ApiError(f"No such version: {version_id}")
        return v

    def latest_version(self, skill_id: str) -> dict:
        v = self.store.one("SELECT * FROM versions WHERE skill_id = ? ORDER BY number DESC LIMIT 1", skill_id)
        if not v:
            raise ApiError(f"Skill {skill_id} has no versions")
        return v

    def skill(self, skill_id: str) -> dict:
        s = self.store.one("SELECT * FROM skills WHERE id = ?", skill_id)
        if not s:
            raise ApiError(f"No such skill: {skill_id}")
        return s

    def load(self, version: dict) -> Skill:
        d = self.version_dir(version)
        return load_skill(d, d.parent)

    # ------------------------------------------------------------------ import
    def import_source(self, source: str, refresh: bool = False, names: list[str] | None = None,
                      claim: Callable[[list[str]], None] | None = None) -> list[dict]:
        """Import every skill found at a local folder, GitHub target or 'library' (or only those whose name or
        folder is in `names`). Re-importing an unchanged skill returns the existing entry; a changed one becomes
        a new version. Imports run one at a time: they share downloaded repositories, and fetching one replaces
        it. `claim` takes the existing skills this import will change, all or none, before anything is written,
        so no other job works on them meanwhile."""
        with self._import_lock:
            return self._import(source, refresh, names, claim)

    def _import(self, source: str, refresh: bool, names: list[str] | None,
                claim: Callable[[list[str]], None] | None) -> list[dict]:
        _root, skills, meta = resolve(source, refresh=refresh)
        if names:
            wanted = {n.lower() for n in names}
            skills = [s for s in skills if s.name.lower() in wanted or Path(s.path).name.lower() in wanted]
            if not skills:
                raise ApiError(f"No skill named {', '.join(names)} in {source}")
        origin_type = meta.get("type", "local")
        plan = []                       # (skill, origin_ref, existing row, last import it changed from)
        for s in skills:
            origin_ref = f"{meta.get('url') or meta.get('input')}#{s.rel}"
            existing = self.store.one("SELECT * FROM skills WHERE origin_ref = ?", origin_ref)
            changed_from = self._changed_since_import(existing, Path(s.path)) if existing else None
            plan.append((s, origin_ref, existing, changed_from))
        if claim:
            claim([existing["id"] for _s, _ref, existing, changed_from in plan if changed_from])
        imported = []
        for s, origin_ref, existing, changed_from in plan:
            src_dir = Path(s.path)
            if existing:
                if changed_from:
                    self.add_version(existing["id"], src_dir, created_by="import", note="Re-imported with changes",
                                     parent_id=changed_from["id"])
                imported.append(self.skill(existing["id"]))
                continue
            imported.append(self._new_skill(s, src_dir, origin_type, origin_ref, meta, source))
        return imported

    def _changed_since_import(self, existing: dict, src_dir: Path) -> dict | None:
        """The version last imported for this skill if the source differs from it, else None. Compared with what
        was last imported, not the newest version: an improved version always differs from the source, and must
        not be buried under a copy of an unchanged source."""
        last_import = self.store.one(
            "SELECT * FROM versions WHERE skill_id = ? AND created_by = 'import' ORDER BY number DESC LIMIT 1",
            existing["id"]) or self.latest_version(existing["id"])
        return last_import if last_import["digest"] != digest(src_dir) else None

    def _new_skill(self, s: Skill, src_dir: Path, origin_type: str, origin_ref: str, meta: dict,
                   source: str) -> dict:
        sid = new_id("sk")
        ts = now()
        origin = {**{k: v for k, v in meta.items() if k != "input"}, "input": source, "rel": s.rel,
                  "path": str(src_dir)}
        self.store.insert("skills", {"id": sid, "name": s.name,
                                     "description": str(s.frontmatter.get("description") or "")[:2000],
                                     "origin_type": origin_type, "origin_ref": origin_ref, "origin": origin,
                                     "stage": "imported", "created_at": ts, "updated_at": ts})
        self._first_version(sid, src_dir, created_by="import", note=f"Imported from {source}")
        return self.skill(sid)

    def _first_version(self, sid: str, src_dir: Path, created_by: str, note: str) -> None:
        """Give a skill row just inserted its first version, or remove the skill: never a skill with no version."""
        try:
            self.add_version(sid, src_dir, created_by=created_by, note=note)
        except BaseException:
            self.store.delete("skills", sid)
            shutil.rmtree(self.root / sid, ignore_errors=True)   # a new id, so only this call wrote there
            raise

    def create_made(self, name: str, folder: Path, description: str, maker_id: str, note: str) -> dict:
        """Register a skill a maker wrote from a description."""
        sid = new_id("sk")
        ts = now()
        loaded = load_skill(folder, folder.parent)
        self.store.insert("skills", {"id": sid, "name": loaded.name or name,
                                     "description": str(loaded.frontmatter.get("description") or "")[:2000],
                                     "origin_type": "made", "origin_ref": f"made:{sid}",
                                     "origin": {"type": "made", "maker": maker_id, "request": description[:4000]},
                                     "stage": "imported", "created_at": ts, "updated_at": ts})
        self._first_version(sid, folder, created_by=maker_id, note=note)
        return self.skill(sid)

    def add_version(self, skill_id: str, src_dir: Path, created_by: str, note: str = "",
                    parent_id: str | None = None) -> dict:
        row = self.store.one("SELECT COALESCE(MAX(number), 0) AS n FROM versions WHERE skill_id = ?", skill_id)
        number = int(row["n"]) + 1 if row else 1
        dest = self.root / skill_id / f"v{number}" / safe_folder_name(src_dir.name)
        dest.mkdir(parents=True)        # fails if the folder exists, so two writers never share it
        try:
            skipped = copy_skill(src_dir, dest, claimed=True)
            if skipped:
                note = (note + " " if note else "") + \
                    f"(not copied, links or names cmd.exe would misread: {', '.join(skipped[:10])})"
            v = self.store.insert("versions", {"id": new_id("v"), "skill_id": skill_id, "number": number,
                                               "path": str(dest), "parent_id": parent_id, "created_by": created_by,
                                               "note": note, "digest": digest(dest), "created_at": now()})
        except BaseException:
            # A v<n> folder with no version row would make every later version of this skill fail at n.
            shutil.rmtree(dest, ignore_errors=True)          # the folder this call just made
            try:
                dest.parent.rmdir()                           # and its v<n> folder, if nothing else is in it
            except OSError:
                pass
            raise
        self.store.update("skills", skill_id, {"updated_at": now()})
        return v

    def scratch_copy(self, version: dict, label: str) -> Path:
        """A disposable copy of a version for a maker to edit; it becomes a version only if the maker succeeds."""
        src = self.version_dir(version)
        dest = self.root / version["skill_id"] / "scratch" / f"{label}-{new_id('s')}" / src.name
        copy_skill(src, dest)
        return dest

    def remove(self, skill_id: str) -> None:
        self.skill(skill_id)
        self.store.delete("skills", skill_id)
        folder = self.root / skill_id
        if folder.exists():
            shutil.rmtree(folder, ignore_errors=True)
