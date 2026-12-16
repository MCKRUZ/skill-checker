"""The Agents and Commands pages: every subagent or custom command Claude Code can load on this computer (yours,
each project's, each plugin's), read live, with whether it loads and what replaces it; and editing, setting aside
and undoing for your own and your projects' files. A plugin's files are only shown: the plugin's next update
would overwrite an edit.

Which copy wins, from Claude Code's docs (see claude_parts): a project's agent beats your agent with the same name
in that project; a skill beats a command with the same name; of two files with one name in one folder, Claude Code
loads only one.
"""
from __future__ import annotations

from pathlib import Path

from .. import claude_code, claude_parts, switches
from ..claude_parts import AGENTS, Part
from ..text_files import TextFileError
from .file_changes import FileChanges
from .protocol import ApiError
from .skill_inventory import skill_meta

USER, PROJECT, PLUGIN = "user", "project", "plugin"


def _need_kind(kind) -> str:
    if kind not in claude_parts.KINDS:
        raise ApiError("kind must be agents or commands")
    return kind


class Parts:
    def __init__(self, user_home: Path, plugin_state, changes: FileChanges) -> None:
        self.home = user_home
        self.plugin_state = plugin_state     # PluginSwitch.state
        self.changes = changes

    # ------------------------------------------------------------------ reading
    def _found(self, kind: str) -> list[dict]:
        """Every file of the kind, with where it comes from, before deciding which copies load."""
        projects = claude_code.projects(self.home)
        labels = claude_code.project_labels(projects)
        rows = [_row(p, USER) for p in claude_parts.in_folder(self.home / ".claude" / kind, kind)]
        for proj in projects:
            rows += [_row(p, PROJECT, proj, labels[proj])
                     for p in claude_parts.in_folder(proj / ".claude" / kind, kind)]
        snap = switches.Snapshot(self.home, projects)
        for plugin in claude_code.plugins(self.home):
            on, differs = self.plugin_state(snap, plugin, labels)
            manifest = claude_code._read_json(plugin.install / ".claude-plugin" / "plugin.json")
            name = str(manifest.get("name") or plugin.id.partition("@")[0])
            for p in claude_parts.in_plugin(plugin.install, manifest, kind, name):
                rows.append({**_row(p, PLUGIN, plugin.project, labels.get(plugin.project, "") if plugin.project
                                    else ""), "plugin": plugin.id, "plugin_on": on, "plugin_differs": differs})
        return rows

    def list(self, kind) -> dict:
        kind = _need_kind(kind)
        rows = self._found(kind)
        _mark_clashes(rows)
        if kind == AGENTS:
            _mark_project_wins(rows)
        else:
            labels = claude_code.project_labels(claude_code.projects(self.home))
            _mark_skill_wins(rows, self._skill_names(), {str(k): v for k, v in labels.items()})
        aside = [{"id": r["id"], "name": r["name"], "file": r["file"], "at": r["at"]}
                 for r in self.changes.set_aside_files(kind)]
        return {"items": rows, "aside": aside, "folder": str(self.home / ".claude" / kind)}

    def _skill_names(self) -> dict[str, list[str]]:
        """Skill names: '' → the ones that load everywhere, a project path → that project's own."""
        out: dict[str, list[str]] = {}
        for f in claude_code.find_skills(self.home):
            if f.origin.get("via") in ("plugin", "claude_ai"):
                continue
            where = "" if f.origin.get("applies") == "global" else str(f.origin.get("project", ""))
            out.setdefault(where, []).append(skill_meta(f.path)[0])
        return out

    def _item(self, kind: str, file: str) -> dict:
        """The listed file the caller means; only files skillcheck lists can be changed through it."""
        key = _key(file)
        match = next((r for r in self._found(kind) if _key(r["file"]) == key), None)
        if not match:
            raise ApiError("That file isn't one Claude Code loads, so skillcheck won't change it.")
        if match["scope"] == PLUGIN:
            raise ApiError("A plugin's own files aren't changed here: its next update would put them back.")
        return match

    def get(self, kind, file: str) -> dict:
        kind = _need_kind(kind)
        item = self._item(kind, file)
        opened = self.changes.open(Path(item["file"]))
        return {**opened, "history": self.changes.history([item["file"]])}

    # ------------------------------------------------------------------ changing
    def save(self, kind, file: str, text: str, version: str) -> dict:
        kind = _need_kind(kind)
        item = self._item(kind, file)

        def check(new_text: str) -> None:
            found = claude_parts.problems(new_text, kind)
            if found:
                raise TextFileError(f"Not saved: {found[0]}.")
        return self.changes.save(kind, item["name"] or Path(file).stem, Path(item["file"]), text, version, check)

    def set_aside(self, kind, file: str, version: str) -> dict:
        kind = _need_kind(kind)
        item = self._item(kind, file)
        return self.changes.set_aside(kind, item["name"] or Path(file).stem, Path(item["file"]), version)


def _key(path: str | Path) -> str:
    return str(Path(path).resolve()).casefold()


def _row(p: Part, scope: str, project: Path | None = None, project_name: str = "") -> dict:
    return {
        "kind": p.kind, "name": p.name, "description": " ".join(p.description.split()),
        "tokens": round((len(p.name) + len(p.description)) / 4) if p.name else 0,
        "file": str(p.file), "scope": scope, "project": str(project or ""), "project_name": project_name,
        "plugin": "", "plugin_on": None, "plugin_differs": [], "fields": p.fields,
        "problems": claude_parts.problems(_text(p.file), p.kind), "replaced_by": "", "replaced_in": [],
        "editable": scope != PLUGIN,
    }


def _text(file: Path) -> str:
    try:
        return file.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
    except OSError:
        return ""


def _mark_clashes(rows: list[dict]) -> None:
    """Two files with one name in the same place: Claude Code loads only one of them."""
    seen: dict[tuple, int] = {}
    for r in rows:
        if r["name"]:
            place = (r["scope"], r["project"], r["plugin"], r["name"])
            seen[place] = seen.get(place, 0) + 1
    for r in rows:
        if r["name"] and seen[(r["scope"], r["project"], r["plugin"], r["name"])] > 1:
            r["problems"] = [*r["problems"], "Another file here has the same name; Claude Code loads only one"]


def _mark_project_wins(rows: list[dict]) -> None:
    """Your agent is replaced in each project that has its own agent with that name."""
    by_name: dict[str, list[str]] = {}
    for r in rows:
        if r["scope"] == PROJECT and r["name"]:
            by_name.setdefault(r["name"], []).append(r["project_name"])
    for r in rows:
        if r["scope"] == USER and r["name"] in by_name:
            r["replaced_in"] = sorted(by_name[r["name"]])
            r["replaced_by"] = PROJECT


def _mark_skill_wins(rows: list[dict], skills: dict[str, list[str]], labels: dict[str, str]) -> None:
    """A skill with a command's name runs instead of the command: everywhere for a skill that loads everywhere,
    in its project for a project's own skill."""
    everywhere = set(skills.get("", []))
    for r in rows:
        if r["scope"] == PLUGIN or not r["name"]:
            continue
        if r["name"] in everywhere:
            r["replaced_by"] = "skill"
        elif r["scope"] == PROJECT and r["name"] in skills.get(r["project"], []):
            r["replaced_by"] = "skill"
        elif r["scope"] == USER:
            r["replaced_in"] = sorted(labels.get(p, p) for p, names in skills.items() if p and r["name"] in names)
            r["replaced_by"] = "skill" if r["replaced_in"] else ""
