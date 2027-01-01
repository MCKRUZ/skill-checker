"""The Memory & rules page: every instruction file Claude Code reads into a session, read live: CLAUDE.md files
(your organization's, yours, each project's and each project's local one), rules folders (yours and each
project's), and Claude's own notes (auto memory). Yours and your projects' can be edited and set aside through the
guarded text writer; each change can be undone.

Rules, from code.claude.com/docs/en/memory, checked 2026-12-16: a rule file with `paths` in its frontmatter loads
only when Claude works with files that match (a list, or one comma-separated line); one without loads in every
session. `@path` in a CLAUDE.md pulls another file in (relative to the file that names it; not inside code; on
Windows a path with backslashes isn't loaded). Of auto memory, the first 200 lines or 25 KB of MEMORY.md load at
the start of each session; its other files are read when needed; `autoMemoryEnabled: false` turns it off. Files
over 4 MiB are skipped. `claudeMdExcludes` (globs on the absolute path, from any settings file) stops a file
loading, except your organization's. A relocated auto memory folder (`autoMemoryDirectory`) isn't followed.
"""
from __future__ import annotations

import re
from pathlib import Path

from .. import claude_code, switches
from ..shared_reads import shared
from ..targets import parse_frontmatter
from ..text_files import TextFileError
from .file_changes import FileChanges
from .projects import log_folder
from .protocol import ApiError

KIND = "memory"
MANAGED, USER, PROJECT, LOCAL = "managed", "user", "project", "local"
MEMORY, RULE, AUTO = "memory", "rule", "auto"
MANAGED_FILE = Path(r"C:\Program Files\ClaudeCode\CLAUDE.md")
PROJECT_MEMORY = (("CLAUDE.md", PROJECT), (".claude/CLAUDE.md", PROJECT), ("CLAUDE.local.md", LOCAL))
AUTO_LINES = 200
AUTO_BYTES = 25 * 1024
MAX_BYTES = 4 * 1024 * 1024
_FENCE = re.compile(r"^(```|~~~).*?^\1", re.M | re.S)
_CODE_SPAN = re.compile(r"`(?:[^`\n]|\n(?![ \t]*\n))*`")    # may wrap a line, not cross a blank one
_IMPORT = re.compile(r"(?:^|(?<=\s))@((?:~|\.{1,2})?[/\\]?[\w.\-/\\~]+)")


class Memory:
    def __init__(self, user_home: Path, changes: FileChanges, managed_file: Path = MANAGED_FILE) -> None:
        self.home = user_home
        self.changes = changes
        self.managed_file = managed_file

    # ------------------------------------------------------------------ reading
    def _found(self) -> list[dict]:
        claude = self.home / ".claude"
        projects = claude_code.projects(self.home)
        labels = claude_code.project_labels(projects)
        user = _settings([switches.user_file(self.home)])
        found = [_memory(self.managed_file, MANAGED), _memory(claude / "CLAUDE.md", USER)]
        found += _rules(claude / "rules", USER)
        rows = [_with_off(r, user, user) for r in found if r]
        for p in projects:
            mine = [_memory(p / rel, scope, p, labels[p]) for rel, scope in PROJECT_MEMORY]
            mine += _rules(p / ".claude" / "rules", PROJECT, p, labels[p])
            mine.append(_auto(log_folder(self.home, p) / "memory", p, labels[p]))
            here = _settings([switches.user_file(self.home), *switches.project_files(p)])
            rows += [_with_off(r, here, user) for r in mine if r]
        seen: set[str] = set()
        out = []
        for row in rows:
            if _key(row["file"]) not in seen:
                seen.add(_key(row["file"]))
                out.append(row)
        return out

    @shared
    def list(self) -> dict:
        aside = [{"id": r["id"], "name": r["name"], "file": r["file"], "at": r["at"]}
                 for r in self.changes.set_aside_files(KIND)]
        return {"items": self._found(), "aside": aside, "folder": str(self.home / ".claude")}

    def _item(self, file: str) -> dict:
        """The listed file the caller means; only files skillcheck lists can be changed through it."""
        key = _key(file)
        match = next((r for r in self._found() if _key(r["file"]) == key), None)
        if not match:
            raise ApiError("That file isn't one Claude Code reads, so skillcheck won't change it.")
        if not match["editable"]:
            raise ApiError("Your organization's instructions are only shown here.")
        return match

    def get(self, file: str) -> dict:
        item = self._item(file)
        return {**self.changes.open(Path(item["file"])), "history": self.changes.history([item["file"]])}

    # ------------------------------------------------------------------ changing
    def save(self, file: str, text: str, version: str) -> dict:
        item = self._item(file)

        def check(new_text: str) -> None:
            found = problems(new_text, item["kind"])
            if found:
                raise TextFileError(f"Not saved: {found[0]}.")
        return self.changes.save(KIND, _label(item), Path(item["file"]), text, version, check)

    def set_aside(self, file: str, version: str) -> dict:
        item = self._item(file)
        return self.changes.set_aside(KIND, _label(item), Path(item["file"]), version)


def _key(path: str | Path) -> str:
    return str(Path(path).resolve()).casefold()


def _label(item: dict) -> str:
    where = item["project_name"] or {USER: "yours", MANAGED: "organization"}.get(item["scope"], "")
    return f"{item['name']} ({where})" if where else item["name"]


def _text(file: Path) -> str:
    try:
        return file.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
    except OSError:
        return ""


def _settings(files: list[Path]) -> dict:
    """What a project's settings say about memory: the exclude globs of every file, and the last file's word on
    auto memory (more specific files win)."""
    excludes: list[str] = []
    auto = None
    for f in files:
        try:
            data = switches.read(f)
        except switches.SettingsError:
            continue
        found = data.get("claudeMdExcludes")
        excludes += [g for g in found if isinstance(g, str)] if isinstance(found, list) else []
        auto = data["autoMemoryEnabled"] if isinstance(data.get("autoMemoryEnabled"), bool) else auto
    return {"excludes": excludes, "auto": auto}


def _with_off(row: dict, here: dict, user: dict) -> dict:
    """Why the file doesn't load although it is there: excluded by a setting, or auto memory switched off."""
    if row["scope"] != MANAGED and any(glob_match(g, row["file"]) for g in here["excludes"]):
        return {**row, "off": "excluded"}
    if row["kind"] == AUTO and (here["auto"] if here["auto"] is not None else user["auto"]) is False:
        return {**row, "off": "auto_memory_off"}
    return row


def glob_match(pattern: str, path: str) -> bool:
    """A settings glob against an absolute path: ** crosses folders, * and ? stay inside one, {a,b} is either."""
    out, i = "", 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif c == "*":
            out, i = out + "[^/]*", i + 1
        elif c == "?":
            out, i = out + "[^/]", i + 1
        elif c == "{" and "}" in pattern[i:]:
            end = pattern.index("}", i)
            out, i = out + "(?:" + "|".join(re.escape(o) for o in pattern[i + 1:end].split(",")) + ")", end + 1
        else:
            out, i = out + re.escape(c), i + 1
    target = path.replace("\\", "/")
    return re.fullmatch(out, target, re.I) is not None or re.fullmatch(out, target.lstrip("/"), re.I) is not None


def _row(kind: str, name: str, file: Path, scope: str, project: Path | None, project_name: str, text: str,
         loaded: str) -> dict:
    try:
        size = file.stat().st_size
    except OSError:
        size = 0
    found = imports(text, file.parent) if kind != AUTO else []
    notes = problems(text, kind) + [f"It pulls in {i['path']}, which isn't there" for i in found if not i["found"]]
    notes += [f"It pulls in {i['path']} with backslashes, which Claude Code doesn't load on Windows: use /"
              for i in found if i["backslash"]]
    if size > MAX_BYTES:
        notes.append("It is over 4 MiB, so Claude Code skips it")
    return {
        "kind": kind, "name": name, "file": str(file), "scope": scope, "project": str(project or ""),
        "project_name": project_name, "lines": text.count("\n") + (0 if text.endswith("\n") or not text else 1),
        "tokens": round(len(loaded) / 4), "paths": rule_paths(text) if kind == RULE else [], "imports": found,
        "problems": notes, "topics": 0, "off": "", "editable": scope != MANAGED,
    }


def rule_paths(text: str) -> list[str]:
    """A rule's `paths`: a list, or one comma-separated line; [] when it has none (it loads every session)."""
    if not text.startswith("---"):
        return []
    paths = parse_frontmatter(text)[0].get("paths")
    items = paths.split(",") if isinstance(paths, str) else paths if isinstance(paths, list) else []
    return [str(p).strip() for p in items if str(p).strip()]


def _memory(file: Path, scope: str, project: Path | None = None, project_name: str = "") -> dict | None:
    if not file.is_file():
        return None
    text = _text(file)
    name = file.name if project is None else file.relative_to(project).as_posix()
    return _row(MEMORY, name, file, scope, project, project_name, text, text)


def _rules(folder: Path, scope: str, project: Path | None = None, project_name: str = "") -> list[dict]:
    """Every rule file in the folder and its subfolders, by its path inside the folder."""
    if not folder.is_dir():
        return []
    out = []
    for f in sorted(folder.rglob("*.md")):
        if f.is_file() and not any(part.startswith(".") for part in f.relative_to(folder).parts):
            text = _text(f)
            out.append(_row(RULE, f.relative_to(folder).as_posix(), f, scope, project, project_name, text, text))
    return out


def _auto(folder: Path, project: Path, project_name: str) -> dict | None:
    """Claude's own notes for the project: MEMORY.md, of which the first lines load; its other files on demand."""
    index = folder / "MEMORY.md"
    if not index.is_file():
        return None
    text = _text(index)
    first = "\n".join(text.split("\n")[:AUTO_LINES]).encode("utf-8")[:AUTO_BYTES].decode("utf-8", "ignore")
    row = _row(AUTO, "MEMORY.md", index, PROJECT, project, project_name, text, first)
    return {**row, "topics": sum(1 for f in folder.glob("*.md") if f.name != "MEMORY.md")}


def imports(text: str, base: Path) -> list[dict]:
    """The files a CLAUDE.md pulls in with @path (not inside code), each with whether it is there, and whether it
    is written with backslashes (which Claude Code doesn't load on Windows)."""
    plain = _CODE_SPAN.sub("", _FENCE.sub("", text))
    out, seen = [], set()
    for m in _IMPORT.finditer(plain):
        raw = m.group(1).rstrip(".,;:)")
        if raw in seen or "/" not in raw.replace("\\", "/") and "." not in raw:
            continue
        seen.add(raw)
        path = Path.home() / raw[2:] if raw.startswith("~/") else Path(raw)
        target = path if path.is_absolute() else base / path
        out.append({"path": raw, "found": target.exists(), "backslash": "\\" in raw})
    return out


def problems(text: str, kind: str) -> list[str]:
    """Why Claude Code would read the file other than as meant, in plain words."""
    if kind != RULE:
        return []
    lines = text.split("\n")
    if lines and lines[0].strip() == "---" and "---" not in (line.strip() for line in lines[1:]):
        return ["Its --- block at the top isn't closed, so Claude Code ignores its paths and loads it every session"]
    return []
