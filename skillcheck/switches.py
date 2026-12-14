"""Claude Code's own on/off switches for skills and plugins, read and written in its settings files.

Two keys matter (code.claude.com/docs, settings reference and plugin loading):

  * skillOverrides: {"<skill name>": "off"} hides a personal or project skill from Claude and from the / menu.
    Entries match skill names only, so one entry covers every copy with that name. Plugin skills ignore it.
  * enabledPlugins: {"<plugin id>": true | false} switches a whole plugin.

Each key can be set in three files; for each entry the most specific file that mentions it wins:
the user's ~/.claude/settings.json (everywhere), then <project>/.claude/settings.json (shared through git),
then <project>/.claude/settings.local.json (this machine only). Verified on Claude Code 2.1.329: a local "on"
beats a shared "off" for the same skill, and a plugin switched off in one project's local file stays on elsewhere.

Writes change one entry and nothing else: the file must parse, the change is written to a temporary file that
replaces the original, a copy of the original is kept, and the file is read back. A file that changed between
the read and the write is not overwritten.
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from . import runner

SKILLS = "skillOverrides"
PLUGINS = "enabledPlugins"
LOCAL = "settings.local.json"
SHARED = "settings.json"


class SettingsError(Exception):
    """A settings file can't be read or written; the message says why in plain words."""


def user_file(home: Path) -> Path:
    return home / ".claude" / SHARED


def project_files(project: Path) -> list[Path]:
    """Least to most specific."""
    return [project / ".claude" / SHARED, project / ".claude" / LOCAL]


def read(path: Path) -> dict:
    """The file's settings; {} when it doesn't exist. Raises SettingsError when it can't be parsed."""
    try:
        text = path.read_text(encoding="utf-8-sig")  # editors on Windows may add a byte-order mark
    except FileNotFoundError:
        return {}
    except OSError as e:
        raise SettingsError(f"{path} can't be read: {e.strerror or e}") from e
    try:
        data = json.loads(text) if text.strip() else {}
    except ValueError as e:
        raise SettingsError(f"{path} isn't valid JSON ({e}), so skillcheck won't change it") from e
    if not isinstance(data, dict):
        raise SettingsError(f"{path} doesn't hold a settings object, so skillcheck won't change it")
    return data


def entry(path: Path, section: str, key: str):
    """The entry's value in one file, or None when the file doesn't set it (or can't be read)."""
    try:
        values = read(path).get(section)
    except SettingsError:
        return None
    return values.get(key) if isinstance(values, dict) else None


def files_for(home: Path, project: Path | None) -> list[Path]:
    return [user_file(home)] + (project_files(project) if project else [])


def effective(home: Path, project: Path | None, section: str, key: str):
    """The value Claude Code uses in `project` (None: everywhere outside projects), and the file it comes from."""
    value, source = None, None
    for f in files_for(home, project):
        v = entry(f, section, key)
        if v is not None:
            value, source = v, f
    return value, source


def write(path: Path, section: str, key: str, value, expect, backup_dir: Path) -> None:
    """Set one entry (None removes it). `expect` is the value the caller saw; if the file now holds something
    else, someone changed it meanwhile and nothing is written."""
    before_text = path.read_text(encoding="utf-8") if path.exists() else None
    data = read(path)
    values = data.get(section)
    if values is not None and not isinstance(values, dict):
        raise SettingsError(f'"{section}" in {path} isn\'t an object, so skillcheck won\'t change it')
    current = (values or {}).get(key)
    if current != expect:
        raise SettingsError(f'{key} in {path} is now {json.dumps(current)}, not {json.dumps(expect)}; it was '
                            "changed outside skillcheck, so nothing was written")
    values = dict(values or {})
    if value is None:
        values.pop(key, None)
    else:
        values[key] = value
    data = {**data, section: values} if values or section in data else data
    if not values:
        data.pop(section, None)
    if before_text is not None:
        backup_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backup_dir / f"{path.parent.parent.name or 'home'}-{path.name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".skillcheck-tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    now_text = path.read_text(encoding="utf-8") if path.exists() else None
    if now_text != before_text:
        tmp.unlink()
        raise SettingsError(f"{path} changed while skillcheck was writing it, so nothing was written")
    os.replace(tmp, path)
    if entry(path, section, key) != value:
        raise SettingsError(f"{path} didn't keep the change; the copy from before is in {backup_dir}")


def _git(project: Path):
    git = runner.which("git")
    if not git:
        return None

    def run(*args: str) -> runner.ProcResult:
        return runner.run([git, "-C", str(project), *args], timeout=60, shims=False)
    return run if run("rev-parse", "--is-inside-work-tree").rc == 0 else None


def needs_git_ignore(project: Path) -> bool:
    """True when the project is in a git repo that doesn't ignore its local settings file yet."""
    run = _git(project)
    return bool(run) and run("check-ignore", "-q", f".claude/{LOCAL}").rc != 0  # type: ignore[misc]


def keep_out_of_git(project: Path) -> str:
    """Make git on this machine ignore the project's local settings file when nothing ignores it yet, through
    .git/info/exclude, which is never committed. Returns what was done, in words, or ''."""
    if not needs_git_ignore(project):
        return ""
    run = _git(project)
    top = Path(run("rev-parse", "--show-toplevel").stdout.strip())  # type: ignore[misc]
    exclude = Path(run("rev-parse", "--git-path", "info/exclude").stdout.strip())  # type: ignore[misc]
    exclude = exclude if exclude.is_absolute() else project / exclude
    rel = (project / ".claude" / LOCAL).resolve().relative_to(top.resolve()).as_posix()
    exclude.parent.mkdir(parents=True, exist_ok=True)
    with exclude.open("a", encoding="utf-8") as f:
        f.write(f"\n/{rel}\n")
    return f"Told git on this computer to ignore {rel} (in {exclude}); nothing committed changes."


class Snapshot:
    """Every switch in the user's file and each project's two files, read once. A file that can't be parsed
    counts as setting nothing, as for Claude Code, which can't use it either."""

    def __init__(self, home: Path, projects: list[Path]) -> None:
        self.projects = list(projects)
        self.files: dict[str, dict] = {}
        for f in [user_file(home)] + [f for p in self.projects for f in project_files(p)]:
            try:
                self.files[str(f)] = read(f)
            except SettingsError:
                self.files[str(f)] = {}
        self.user = str(user_file(home))

    def value(self, file: Path | str, section: str, key: str):
        values = self.files.get(str(file), {}).get(section)
        return values.get(key) if isinstance(values, dict) else None

    def effective(self, project: Path | None, section: str, key: str, default=None):
        value = self.value(self.user, section, key)
        for f in project_files(project) if project else []:
            v = self.value(f, section, key)
            value = v if v is not None else value
        return default if value is None else value

    def entries(self) -> list[tuple[str, str, str, object]]:
        """(file, section, key, value) for every switch set anywhere."""
        return [(f, section, key, value) for f, data in self.files.items() for section in (SKILLS, PLUGINS)
                if isinstance(data.get(section), dict) for key, value in data[section].items()]
