"""Findings the owner has read and marked as not a problem.

A mark belongs to one skill and one finding: the same checker, severity, rule, title, file and line (or, without a
line, the same words). It is tied to the exact contents of the flagged file and of the skill's files which that file or
the finding mentions, so it stops applying when one of them changes. A finding that names no file inside the skill is
tied to the whole skill instead. Only a person can make one, from the report page."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path, PurePosixPath

from ..models import Finding, SkillResult
from .store import Store, new_id, now
from .workspace import digest, walk_skill

Key = tuple[str, str, str, str, str, int | None, str]
_COLUMNS = ("tool", "severity", "rule", "title", "file", "line", "content")


class Marks:
    def __init__(self, store: Store) -> None:
        self.store = store

    def add(self, skill_id: str, folder: Path, findings: list[Finding], reason: str) -> None:
        keys = _keys(folder, findings)
        self.remove(skill_id, folder, findings)      # marking again replaces the reason
        for key in dict.fromkeys(keys):
            self.store.insert("finding_marks", {"id": new_id("mrk"), "skill_id": skill_id,
                                                **dict(zip(_COLUMNS, key, strict=True)), "reason": reason, "at": now()})

    def remove(self, skill_id: str, folder: Path, findings: list[Finding]) -> None:
        gone = set(_keys(folder, findings))
        for row in self._rows(skill_id):
            if _row_key(row) in gone:
                self.store.delete("finding_marks", row["id"])

    def apply(self, skill_id: str, folder: Path, result: SkillResult) -> bool:
        """Note on each finding why it was checked, or clear a note that no longer holds. True if any changed."""
        reasons = {_row_key(row): row["reason"] for row in self._rows(skill_id)}
        findings = [f for run in result.runs for f in run.findings]
        if not reasons and not any(f.checked for f in findings):
            return False
        changed = False
        for f, key in zip(findings, _keys(folder, findings), strict=True):
            reason = reasons.get(key, "")
            changed = changed or f.checked != reason
            f.checked = reason
        return changed

    def _rows(self, skill_id: str) -> list[dict]:
        return self.store.all("SELECT * FROM finding_marks WHERE skill_id = ?", skill_id)


def _row_key(row: dict) -> Key:
    return tuple(row[c] for c in _COLUMNS)  # type: ignore[return-value]


def _keys(folder: Path, findings: list[Finding]) -> list[Key]:
    """Scanner output is untrusted: the file it names is only looked up among the skill's own files, never opened as
    a path, because on Windows even checking a network path can send the user's sign-in to another machine."""
    files = {rel.as_posix(): path for rel, path, kind in walk_skill(folder) if kind == "file"}
    data = {rel: path.read_bytes() for rel, path in files.items()}
    whole = "skill:" + digest(folder)

    def content(f: Finding, file: str) -> str:
        if file not in data:
            return whole
        text = "\n".join((f.title, f.message, f.evidence, data[file].decode("utf-8", errors="ignore")))
        h = hashlib.sha256()
        for rel in [file, *(rel for rel in sorted(data) if rel != file and _names(text, rel))]:
            h.update(f"{rel}\0{hashlib.sha256(data[rel]).hexdigest()}\0".encode())
        if f.line is None:      # nothing pins it to a place, so only the same words are the same warning
            h.update(f"{f.message}\0{f.evidence}".encode())
        return "file:" + h.hexdigest()

    keys = []
    for f in findings:
        file = (f.file or "").replace("\\", "/").removeprefix("./")
        keys.append((f.tool, f.severity, f.rule, f.title, file, f.line, content(f, file)))
    return keys


def _names(text: str, rel: str) -> bool:
    """Whether the text mentions a file, with or without its ending: scripts are often loaded as "./lib"."""
    return re.search(rf"(?<![\w-]){re.escape(PurePosixPath(rel).stem)}(?![\w-])", text) is not None
