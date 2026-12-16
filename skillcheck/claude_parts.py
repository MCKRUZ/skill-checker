"""Claude Code's subagents and custom commands: Markdown files with a frontmatter block, read from folders.

Rules, from code.claude.com/docs (sub-agents, skills, plugins reference), checked 2026-12-16:

  * Agents load from ~/.claude/agents, <project>/.claude/agents and a plugin's agents/ folder, each searched
    with its subfolders. An agent is named by its frontmatter `name`, not its file name; a file without one is
    documentation kept beside the agents and isn't loaded. `name` and `description` are required.
  * Commands load from ~/.claude/commands, <project>/.claude/commands and a plugin's commands/ folder. A command
    is named by its path: frontend/component.md is /frontend:component. Its description falls back to the first
    line of text. (The docs list only the project folder; Claude Code on this computer loads the personal one
    too: its own skill list shows the commands kept there.)
  * A plugin's agents and commands are named under the plugin, as <plugin>:<name>; a plugin agent's subfolder
    adds a segment too.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .targets import parse_frontmatter

AGENTS, COMMANDS = "agents", "commands"
KINDS = (AGENTS, COMMANDS)
REQUIRED = {AGENTS: ("name", "description"), COMMANDS: ()}


@dataclass(frozen=True)
class Part:
    kind: str
    name: str            # what Claude Code calls it; '' for an agent file without a name (not loaded)
    description: str
    file: Path
    fields: dict = field(default_factory=dict)   # the rest of the frontmatter, made fit to show


def _text(v) -> str:
    return v.strip() if isinstance(v, str) else ""


def _shown(v):
    """A frontmatter value as the page shows it: text, yes/no, a number or a list of text; anything deeper is
    only said to be set."""
    if isinstance(v, (str, bool, int, float)):
        return v
    if isinstance(v, list) and all(isinstance(x, (str, int, float)) for x in v):
        return [str(x) for x in v]
    return "set" if v not in (None, "", [], {}) else None


def _first_line(body: str) -> str:
    line = next((x.strip() for x in body.splitlines() if x.strip()), "")
    return line.lstrip("#").strip()


def read(file: Path, kind: str, name: str = "") -> Part:
    """One file. `name` is a command's name from its path; an agent's comes from its frontmatter."""
    try:
        fm, body = parse_frontmatter(file.read_text(encoding="utf-8-sig", errors="replace"))
    except OSError:
        fm, body = {}, ""
    description = _text(fm.get("description"))
    if kind == AGENTS:
        name = _text(fm.get("name"))
    elif not description:
        description = _first_line(body)
    rest = {k: _shown(v) for k, v in fm.items() if k not in ("name", "description")}
    return Part(kind, name, description, file, {k: v for k, v in rest.items() if v is not None})


def _files(folder: Path) -> list[Path]:
    return sorted(folder.rglob("*.md")) if folder.is_dir() else []


def _scoped(plugin: str, sub: tuple, name: str) -> str:
    return ":".join(x for x in (plugin, *sub, name) if x)


def in_folder(folder: Path, kind: str, plugin: str | None = None) -> list[Part]:
    """Every agent or command in a folder and its subfolders, named as Claude Code names them. `plugin` is set
    when the folder is a plugin's: its name, which prefixes every name ('' to leave the prefix off)."""
    out = []
    for f in _files(folder):
        rel = f.relative_to(folder)
        part = read(f, kind, ":".join(rel.with_suffix("").parts))
        if plugin is not None and part.name:
            sub = rel.parent.parts if kind == AGENTS else ()
            part = Part(kind, _scoped(plugin, sub, part.name), part.description, f, part.fields)
        out.append(part)
    return out


def plugin_folders(install: Path, listed, kind: str) -> list[Path]:
    """A plugin's folder for the kind, plus the folders or files its manifest lists for it."""
    paths = [listed] if isinstance(listed, str) else [p for p in listed or [] if isinstance(p, str)]
    return [install / kind, *(install / p for p in paths)]


def in_plugin(install: Path, manifest: dict, kind: str, plugin: str) -> list[Part]:
    """A plugin's agents or commands, each file once. A manifest entry may name one file rather than a folder."""
    out, seen = [], set()
    for p in plugin_folders(install, manifest.get(kind), kind):
        if p.is_file() and p.suffix == ".md":
            part = read(p, kind, p.stem)
            found = [Part(kind, _scoped(plugin, (), part.name), part.description, p, part.fields)
                     if part.name else part]
        else:
            found = in_folder(p, kind, plugin)
        for part in found:
            if part.file.resolve() not in seen:
                seen.add(part.file.resolve())
                out.append(part)
    return out


def problems(text: str, kind: str) -> list[str]:
    """Why a file's text wouldn't load as it should, in plain words; [] when it is fine. A frontmatter block that
    is opened must be closed, and an agent needs its name and description."""
    if text.startswith("---") and not _closed(text):
        return ["The block at the top that starts with --- isn't closed with another --- line"]
    fm = parse_frontmatter(text)[0]
    return [f"It has no {key}, so Claude Code won't load it as an agent" for key in REQUIRED[kind]
            if not _text(fm.get(key))]


def _closed(text: str) -> bool:
    lines = text.splitlines()
    return any(line.strip() == "---" for line in lines[1:])
