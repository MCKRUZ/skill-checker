"""Every change skillcheck makes to one of Claude Code's Markdown files (an edit, or setting the file aside), with
the bytes it replaced kept, so each can be undone. Only the latest change to a file can be undone while nothing
else has touched the file since: Undo never overwrites a later edit.

Which files may be changed is the caller's decision (it checks a file is one it listed); this module only does the
change safely and remembers it.
"""
from __future__ import annotations

from pathlib import Path

from .. import text_files
from ..text_files import TextFileError
from .protocol import ApiError
from .store import Store, new_id, now

EDIT, ASIDE = "edit", "aside"


class FileChanges:
    def __init__(self, store: Store, app_home: Path) -> None:
        self.store = store
        self.backups = app_home / "backups" / "files"
        self.aside_root = app_home / "aside"

    def open(self, file: Path) -> dict:
        """The file's text and its version, for an editor. Raises ApiError when it can't be edited safely."""
        try:
            raw = text_files.read_bytes(file)
            if raw is None:
                raise ApiError(f"{file} isn't there any more")
            return {"text": text_files.decode(raw), "version": text_files.digest(raw)}
        except TextFileError as e:
            raise ApiError(str(e)) from e

    def save(self, kind: str, name: str, file: Path, text: str, expect: str, check=None) -> dict:
        change_id = new_id("fc")
        backup = self.backups / change_id / file.name
        try:
            before, after = text_files.write(file, text, expect, backup, check)
        except TextFileError as e:
            raise ApiError(str(e)) from e
        return self._record(change_id, kind, EDIT, name, file, "", before, after, str(backup))

    def set_aside(self, kind: str, name: str, file: Path, expect: str) -> dict:
        """Move the file into skillcheck's own folder, where Claude Code doesn't read it."""
        change_id = new_id("fc")
        target = self.aside_root / kind / change_id / file.name
        try:
            text_files.move(file, target, expect)
        except TextFileError as e:
            raise ApiError(str(e)) from e
        return self._record(change_id, kind, ASIDE, name, file, str(target), expect, expect, "")

    def undo(self, change_id: str) -> dict:
        row = self.store.one("SELECT * FROM file_changes WHERE id = ?", change_id)
        if not row:
            raise ApiError("There is no such change to undo.")
        if row["undone_at"]:
            raise ApiError("That change was undone already.")
        file = Path(row["file"])
        try:
            if row["action"] == ASIDE:
                text_files.move(Path(row["moved_to"]), file, row["after_sha"])
            else:
                data = text_files.read_bytes(Path(row["backup"])) if row["backup"] else None
                if data is None:
                    raise ApiError("The copy from before this change is gone, so it can't be undone.")
                text_files.restore(file, data, row["after_sha"], self.backups / new_id("fc") / file.name)
        except TextFileError as e:
            raise ApiError(f"{e}. The change can't be undone without losing that.") from e
        return self.store.update("file_changes", change_id, {"undone_at": now()}) or row

    def history(self, files: list[str]) -> list[dict]:
        """Changes to these files, newest first."""
        if not files:
            return []
        marks = ",".join("?" * len(files))
        return self.store.all(f"SELECT * FROM file_changes WHERE file IN ({marks}) ORDER BY at DESC, rowid DESC",
                              *files)

    def set_aside_files(self, kind: str) -> list[dict]:
        """The files of a kind that are set aside now (not undone)."""
        return self.store.all("SELECT * FROM file_changes WHERE kind = ? AND action = ? AND undone_at IS NULL "
                              "ORDER BY at DESC", kind, ASIDE)

    def _record(self, change_id: str, kind: str, action: str, name: str, file: Path, moved_to: str,
                before: str, after: str, backup: str) -> dict:
        return self.store.insert("file_changes", {
            "id": change_id, "kind": kind, "action": action, "name": name, "file": str(file),
            "moved_to": moved_to, "before_sha": before, "after_sha": after, "backup": backup, "at": now()})
