"""Claude Code's own on/off switches for skills and plugins, read and written in its settings files.

Two keys matter (code.claude.com/docs, settings reference and plugin loading):

  * skillOverrides: {"<skill name>": "off"} hides a personal or project skill from Claude and from the / menu;
    "user-invocable-only" hides it from Claude alone, so typing its name still runs it.
    Entries match skill names only, so one entry covers every copy with that name. Plugin skills ignore it.
  * enabledPlugins: {"<plugin id>": true | false} switches a whole plugin.

Each key can be set in three files; for each entry the most specific file that mentions it wins:
the user's ~/.claude/settings.json (everywhere), then <project>/.claude/settings.json (shared through git),
then <project>/.claude/settings.local.json (this machine only). Verified on Claude Code 2.1.329: a local "on"
beats a shared "off" for the same skill, and a plugin switched off in one project's local file stays on elsewhere.

Writes change one value and nothing else, at a section/key or at any key path (~/.claude.json keeps per-project
lists such as projects["<path>"].disabledMcpServers): the file must parse and not be empty, the change is written
to a temporary file that replaces the original, a copy of the original bytes is kept, and the file is read back.
A file that changed between the read and the write is not overwritten; the write is tried once more from a fresh
read, because running Claude Code sessions rewrite ~/.claude.json often.
"""
from __future__ import annotations

import json
import os
import stat
from collections.abc import Callable, Sequence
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
    """The file's settings; {} when it doesn't exist or is empty. Raises SettingsError when it can't be parsed."""
    return _parse(path, _read_bytes(path), empty_ok=True)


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
    """Set one entry (None removes it, and the section with it once empty). `expect` is the value the caller
    saw; if the file now holds something else, someone changed it meanwhile and nothing is written."""
    write_path(path, (section, key), value, expect, backup_dir, prune_empty=True)


def write_path(path: Path, keys: Sequence[str], value, expect, backup_dir: Path, *,
               prune_empty: bool = False) -> None:
    """Set the value at a key path such as ("projects", "C:/x/proj", "disabledMcpServers"); None removes it.
    Missing objects on the path are created; an object emptied by a removal is kept unless `prune_empty`.
    `expect` is the value the caller saw. ~/.claude.json is rewritten by running Claude Code sessions, so when
    only the whole-file check fails (the file changed, the value didn't), the write is tried once more from a
    fresh read. The bytes replaced are copied to `backup_dir` first."""
    keys = tuple(keys)

    def change(data: dict) -> dict:
        _check_parents(path, data, keys)
        current = _value_at(data, keys)
        if current != expect:
            raise SettingsError(f"{keys[-1]} in {path} is now {json.dumps(current)}, not {json.dumps(expect)}; it "
                                "was changed outside skillcheck, so nothing was written")
        return _set_at(data, keys, value, prune_empty)

    _apply(path, change, backup_dir)
    if _value_at(read(path), keys) != value:
        raise SettingsError(f"{path} didn't keep the change; the copy from before is in {backup_dir}")


Membership = tuple[Sequence[str], str, bool, bool]   # (list's key path, name, put in?, was it in?)
# Lists whose entries are objects rather than names: the entry a name stands for.
OBJECT_LISTS = {("deniedMcpServers",): "serverName"}


def list_entry(keys: Sequence[str], name: str) -> object:
    field = OBJECT_LISTS.get(tuple(keys))
    return {field: name} if field else name


def set_members(path: Path, edits: Sequence[Membership], backup_dir: Path) -> None:
    """Put names into lists, or take them out, in one write of the file, leaving the lists' other names alone
    (Claude Code may have changed those meanwhile). In an OBJECT_LISTS list a name stands for its object entry.
    Each edit says whether the caller saw the name in its list;
    if any is no longer so, someone changed it meanwhile and nothing at all is written."""
    edits = [(tuple(keys), list_entry(keys, item), member, expect) for keys, item, member, expect in edits]

    def change(data: dict) -> dict:
        for keys, item, member, expect in edits:
            _check_parents(path, data, keys)
            current = _value_at(data, keys)
            if current is not None and not isinstance(current, list):
                raise SettingsError(f"{keys[-1]} in {path} isn't a list, so skillcheck won't change it")
            have = list(current or [])
            if (item in have) != expect:
                raise SettingsError(f"{item} is {'no longer' if expect else 'already'} in {keys[-1]} in {path}; "
                                    "it was changed outside skillcheck, so nothing was written")
            new = have + [item] if member and item not in have else have if member else [x for x in have
                                                                                         if x != item]
            data = _set_at(data, keys, new, False)
        return data

    _apply(path, change, backup_dir)
    after = read(path)
    if any((item in (_value_at(after, keys) or [])) != member for keys, item, member, _ in edits):
        raise SettingsError(f"{path} didn't keep the change; the copy from before is in {backup_dir}")


def _apply(path: Path, change: Callable[[dict], dict], backup_dir: Path) -> None:
    """Replace the file with change(its settings); once more from a fresh read if it changed meanwhile."""
    for _ in range(2):
        try:
            _write_once(path, change, backup_dir)
            return
        except _Raced:
            continue
    raise SettingsError(f"Claude Code (or another program) was writing {path} at the same moment; nothing "
                        "was changed, try again")


class _Raced(Exception):
    """The file's bytes changed between skillcheck's read and its replace."""


def _read_bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as e:
        raise SettingsError(f"{path} can't be read: {e.strerror or e}") from e


def _parse(path: Path, raw: bytes | None, empty_ok: bool) -> dict:
    """The settings in `raw`, the file's bytes (None: no file, so {})."""
    if raw is None:
        return {}
    try:
        text = raw.decode("utf-8-sig")  # editors on Windows may add a byte-order mark
        if not text.strip():
            if empty_ok:
                return {}
            raise SettingsError(f"{path} is empty, so skillcheck won't change it")
        data = json.loads(text)
    except ValueError as e:
        raise SettingsError(f"{path} isn't valid JSON ({e}), so skillcheck won't change it") from e
    if not isinstance(data, dict):
        raise SettingsError(f"{path} doesn't hold a settings object, so skillcheck won't change it")
    return data


def _value_at(data: dict, keys: tuple) -> object:
    """The value at the key path, or None when it or a parent is missing or a parent isn't an object."""
    node: object = data
    for k in keys:
        if not isinstance(node, dict):
            return None
        node = node.get(k)
    return node


def _check_parents(path: Path, data: dict, keys: tuple) -> None:
    node: object = data
    for depth, k in enumerate(keys[:-1], start=1):
        node = node.get(k)  # type: ignore[union-attr]
        if node is None:
            return
        if not isinstance(node, dict):
            where = " → ".join(json.dumps(p, ensure_ascii=False) for p in keys[:depth])
            raise SettingsError(f"{where} in {path} isn't an object, so skillcheck won't change it")


def _set_at(node: dict | None, keys: tuple, value, prune_empty: bool) -> dict:
    """A copy of `node` with the value at `keys` set (None: removed). Key order is kept."""
    node = dict(node or {})
    head, rest = keys[0], keys[1:]
    if not rest:
        if value is None:
            node.pop(head, None)
        else:
            node[head] = value
        return node
    if value is None and node.get(head) is None:
        return node                              # nothing to remove: create no parents for it
    child = _set_at(node.get(head), rest, value, prune_empty)
    if child or not prune_empty:
        node[head] = child
    else:
        node.pop(head, None)
    return node


def _render(data: dict) -> bytes:
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _write_once(path: Path, change: Callable[[dict], dict], backup_dir: Path) -> None:
    raw = _read_bytes(path)
    new = change(_parse(path, raw, empty_ok=False))
    # ~/.claude.json holds servers' env values: nothing written here is more readable than the file it replaces.
    mode = stat.S_IMODE(path.stat().st_mode) if raw is not None else 0o600
    if raw is not None:   # a retry rewrites this copy with the bytes it is about to replace
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup_dir.chmod(0o700)
        _write_private(backup_dir / f"{path.parent.parent.name or 'home'}-{path.name}", raw, 0o600)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".skillcheck-tmp")
    try:
        _write_private(tmp, _render(new), mode)
        if _read_bytes(path) != raw:
            raise _Raced()
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _write_private(file: Path, data: bytes, mode: int) -> None:
    """Write the file with `mode` from its first byte, whatever the umask (Windows applies the folder's rules)."""
    fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), mode)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.chmod(file, mode)    # the file may have existed with a looser mode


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
