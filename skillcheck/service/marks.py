"""Findings the owner has read and marked as not a problem.

A mark belongs to one skill and one finding: the same checker, severity, rule, title, file and line (or, without a
line, the same words). It holds only while nothing in the skill changes. Keeping it for longer would mean working out
which files a warning rests on, and text alone can't answer that safely. Only a person can make one, from the report
page."""
from __future__ import annotations

import hashlib
from pathlib import Path

from ..models import Finding, SkillResult
from .store import Store, new_id, now
from .workspace import digest

Key = tuple[str, str, str, str, str, int | None, str]
COLUMNS = ("tool", "severity", "rule", "title", "file", "line", "content")


class Marks:
    def __init__(self, store: Store) -> None:
        self.store = store

    def add(self, skill_id: str, folder: Path, findings: list[Finding], reason: str) -> None:
        keys = finding_keys(folder, findings)
        self.remove(skill_id, folder, findings)      # marking again replaces the reason
        for key in dict.fromkeys(keys):
            self.store.insert("finding_marks", {"id": new_id("mrk"), "skill_id": skill_id,
                                                **dict(zip(COLUMNS, key, strict=True)), "reason": reason, "at": now()})

    def remove(self, skill_id: str, folder: Path, findings: list[Finding]) -> None:
        gone = set(finding_keys(folder, findings))
        for row in self._rows(skill_id):
            if row_key(row) in gone:
                self.store.delete("finding_marks", row["id"])

    def apply(self, skill_id: str, folder: Path, result: SkillResult) -> bool:
        """Note on each finding why it was checked, or clear a note that no longer holds. True if any changed."""
        reasons = {row_key(row): row["reason"] for row in self._rows(skill_id)}
        findings = [f for run in result.runs for f in run.findings]
        if not reasons and not any(f.checked for f in findings):
            return False
        changed = False
        for f, key in zip(findings, finding_keys(folder, findings), strict=True):
            reason = reasons.get(key, "")
            changed = changed or f.checked != reason
            f.checked = reason
        return changed

    def _rows(self, skill_id: str) -> list[dict]:
        return self.store.all("SELECT * FROM finding_marks WHERE skill_id = ?", skill_id)


def row_key(row: dict) -> Key:
    return tuple(row[c] for c in COLUMNS)  # type: ignore[return-value]


def finding_keys(folder: Path, findings: list[Finding]) -> list[Key]:
    skill = digest(folder)
    keys = []
    for f in findings:
        # without a line nothing pins it to a place, so only the same words are the same warning
        words = "" if f.line is not None else hashlib.sha256(f"{f.message}\0{f.evidence}".encode()).hexdigest()
        file = (f.file or "").replace("\\", "/").removeprefix("./")
        keys.append((f.tool, f.severity, f.rule, f.title, file, f.line, f"{skill}:{words}"))
    return keys
