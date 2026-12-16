"""Every Claude Code settings file on this computer that a page reads: your organization's (managed), yours, and each
project's shared and local file, each once (home is often listed as a project too, and its .claude/settings.json is
then your own file)."""
from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

from .. import claude_code, switches
from .protocol import ApiError

USER, PROJECT, LOCAL, MANAGED = "user", "project", "local", "managed"
YOURS = (USER, PROJECT, LOCAL)
MANAGED_FILE = Path(r"C:\Program Files\ClaudeCode\managed-settings.json")


class SettingsFile(NamedTuple):
    file: Path
    scope: str
    project: Path | None
    project_name: str


def key(path: str | Path) -> str:
    return str(Path(path).resolve()).casefold()


def settings_files(home: Path, managed_file: Path = MANAGED_FILE) -> list[SettingsFile]:
    projects = claude_code.projects(home)
    labels = claude_code.project_labels(projects)
    found = [SettingsFile(managed_file, MANAGED, None, ""), SettingsFile(switches.user_file(home), USER, None, "")]
    for p in projects:
        shared, local = switches.project_files(p)
        found += [SettingsFile(shared, PROJECT, p, labels[p]), SettingsFile(local, LOCAL, p, labels[p])]
    seen: set[str] = set()
    out = []
    for entry in found:
        if key(entry.file) not in seen:
            seen.add(key(entry.file))
            out.append(entry)
    return out


def yours(home: Path, file: str, managed_file: Path = MANAGED_FILE) -> SettingsFile:
    """The settings file a change names, if it is yours or a project's: never your organization's."""
    match = next((f for f in settings_files(home, managed_file) if f.scope in YOURS and key(f.file) == key(file)),
                 None)
    if not match:
        raise ApiError("That isn't your settings file or one of your projects', so skillcheck won't change it.")
    return match


def read(file: Path) -> dict:
    """The file's settings; {} when it is missing or can't be parsed (Claude Code can't use it either)."""
    try:
        return switches.read(file)
    except switches.SettingsError:
        return {}
