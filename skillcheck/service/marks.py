"""Findings the owner has read and marked as not a problem.

A mark belongs to one skill and one finding: the same checker, severity, rule, title, file and line (or, without a
line, the same words). It is tied to the exact contents of the flagged file, of the skill's scripts and data, and of
the documents they mention, so it stops applying when one of them changes. A finding that names no file inside the
skill is tied to the whole skill instead. Only a person can make one, from the report page."""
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
    files = {rel.as_posix(): path.read_bytes() for rel, path, kind in walk_skill(folder) if kind == "file"}
    whole = "skill:" + digest(folder)

    def content(f: Finding, file: str) -> str:
        rests_on = _rests_on(f, file, files) if file in files else None
        if rests_on is None:
            return whole
        h = hashlib.sha256()
        for rel in sorted(rests_on):
            h.update(f"{rel}\0{hashlib.sha256(files[rel]).hexdigest()}\0".encode())
        if f.line is None:      # nothing pins it to a place, so only the same words are the same warning
            h.update(f"{f.message}\0{f.evidence}".encode())
        return "file:" + h.hexdigest()

    keys = []
    for f in findings:
        file = (f.file or "").replace("\\", "/").removeprefix("./")
        keys.append((f.tool, f.severity, f.rule, f.title, file, f.line, content(f, file)))
    return keys


def _rests_on(f: Finding, file: str, files: dict[str, bytes]) -> set[str] | None:
    """The files a finding could depend on: its own, every script and data file (they load each other in ways no search
    can follow), and each document named by the finding or by a file already counted. None means one of those documents
    can't be read as text, so it could be any."""
    documents = {rel for rel in files if rel.lower().endswith(".md")}
    found = (files.keys() - documents) | {file}
    texts, read = [f"{f.title}\n{f.message}\n{f.evidence}"], set(found)
    while read:
        for rel in read:
            try:
                texts.append(files[rel].decode("utf-8"))
            except UnicodeDecodeError:
                if rel in documents:
                    return None
        read = {rel for rel in documents - found if any(_names(text, rel) for text in texts)}
        texts = []
        found |= read
    return found


def _names(text: str, rel: str) -> bool:
    """Whether the text mentions a document, by its name with or without the ending, or by a folder it's in."""
    path = PurePosixPath(rel)
    words = "|".join(re.escape(word) for word in (path.stem, *path.parent.parts))
    return re.search(rf"(?<![\w-])(?:{words})(?![\w-])", text, re.IGNORECASE) is not None
