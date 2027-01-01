"""Every skill Claude Code can load on this machine, each labelled with where it applies and where it came from.

Claude Code reads skills from three kinds of place:

  * the personal folder, ~/.claude/skills/<name>: loaded in every project. A skill there is the user's own
    folder, a link into ~/.agents/skills made by a skill-pack installer (~/.agents/.skill-lock.json names the
    repo), a skill synced from the Claude.ai account (synced/<account>/<name>), or a link into a project;
  * enabled plugins: <plugin>/skills/<name>, plus the folders the plugin's manifest lists under "skills", or a
    SKILL.md at the plugin root when it has neither. A user-scope plugin applies everywhere; one installed for
    a project applies there only. Disabled plugins are skipped, since Claude Code does not load them. Plugins
    synced from the Claude.ai account live apart, under ~/.claude/plugins/synced, and are on unless turned off;
  * projects, <project>/.claude/skills/<name>: loaded only in that project. The projects are the ones Claude
    Code has opened (~/.claude.json), less the home folder (its skills folder is the personal one) and Claude
    Code's session worktrees, which are copies of their project.

A skill reachable two ways (a personal link into a project's skills folder) is listed once, for the wider reach.
Only these folders are read; nothing is searched recursively.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from .runner import is_link
from .shared_reads import shared
from .targets import parse_frontmatter

SOURCE = "claude-code"


@dataclass(frozen=True)
class Found:
    path: Path                  # the folder holding SKILL.md, as Claude Code reaches it
    rel: str                    # its path inside the place it was found
    ref: str                    # stable identity: <personal folder>#<rel>, plugin:<id>#<rel>, project:<key>#<rel>
    origin: dict = field(default_factory=dict)    # applies, via, and project / plugin / repo / linked_from


@shared
def real_key(p: Path) -> str:
    return os.path.normcase(os.path.realpath(p))


# Folder names that say what kind of folder it is but not which project: these take their parent's name too.
VAGUE_FOLDERS = frozenset({
    "api", "app", "apps", "backend", "client", "code", "dev", "docs", "frontend", "main", "packages", "project",
    "projects", "repo", "repos", "server", "site", "source", "src", "temp", "test", "tests", "tmp", "web", "work",
    "workspace",
})


def project_label(p: Path, depth: int = 1) -> str:
    """A project's display name: its folder name, with parent folders in front while the first one shown is vague
    (ApplicationTemplate\\src) or `depth` asks for more. The whole path when the folders run out first (C:\\temp, C:\\)."""
    names = p.parts[1:] if p.anchor else p.parts
    if depth > len(names):
        return str(p)
    n = depth
    while n < len(names) and names[-n].lower() in VAGUE_FOLDERS:
        n += 1
    return str(p) if names[-n].lower() in VAGUE_FOLDERS else str(Path(*names[-n:]))


def project_labels(paths) -> dict[Path, str]:
    """Display names for a list of projects: project_label, except that folders with the same name each show their
    parent, and more parent folders where two would still read the same."""
    paths = list(paths)
    named: dict[str, int] = {}
    for p in paths:
        named[p.name.lower()] = named.get(p.name.lower(), 0) + 1
    depth = {p: 2 if p.name and named[p.name.lower()] > 1 else 1 for p in paths}
    while True:
        labels = {p: project_label(p, depth[p]) for p in depth}
        seen: dict[str, int] = {}
        for label in labels.values():
            seen[label.lower()] = seen.get(label.lower(), 0) + 1
        clashing = [p for p, label in labels.items() if seen[label.lower()] > 1 and project_label(p, depth[p] + 1) != label]
        if not clashing:
            return labels
        for p in clashing:
            depth[p] += 1


SYSTEM_FOLDERS = frozenset({"windows", "program files", "program files (x86)", "programdata"})
HOME_FOLDERS = frozenset({"documents", "downloads", "desktop", "pictures", "music", "videos"})


def folder_group(p: Path, listed: list[Path], home: Path) -> str:
    """"project", or "other" for a folder Claude Code was opened in that isn't one: a drive, a system or app folder,
    one of the home folder's own (Documents, Downloads...) or anything in Downloads, a temp folder, ~/.claude, or a
    folder that holds other listed projects without being one itself (no .git, no CLAUDE.md)."""
    if p.parent == p:
        return "other"
    names = [n.lower() for n in (p.parts[1:] if p.anchor else p.parts)]
    if names and names[0] in SYSTEM_FOLDERS:
        return "other"
    try:
        rel = [n.lower() for n in p.relative_to(home).parts]
    except ValueError:
        rel = []
    if rel[:1] == ["onedrive"]:
        rel = rel[1:]
    if rel[:1] in (["appdata"], ["downloads"]) or rel == [".claude"] or (len(rel) == 1 and rel[0] in HOME_FOLDERS):
        return "other"
    if names and names[-1] in ("temp", "tmp"):
        return "other"
    holds = any(p in q.parents for q in listed)
    if holds and not (p / ".git").exists() and not (p / "CLAUDE.md").is_file():
        return "other"
    return "project"


def project_choices(home: Path) -> list[dict]:
    """The projects to pick from, by name (case ignored), each with the folder it sits in (~ for the home folder),
    then the other folders Claude Code was opened in (folder_group), by name too."""
    def parent(p: Path) -> str:
        up = p.parent
        if up == p:
            return ""
        try:
            return str(Path("~") / up.relative_to(home)) if up != home else "~"
        except ValueError:
            return str(up)

    listed = projects(home)
    labels = project_labels(listed)
    out = [{"path": str(p), "name": name, "parent": parent(p), "group": folder_group(p, listed, home)}
           for p, name in labels.items()]
    return sorted(out, key=lambda c: (c["group"] != "project", c["name"].lower(), c["path"].lower()))


@shared
def project_key(p: Path) -> str:
    return os.path.normcase(str(Path(p).resolve()))


@shared
def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))  # tolerate a byte-order mark
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _skill_folders(folder: Path) -> list[Path]:
    """`folder` itself if it is a skill, else its non-hidden children that are (one level, links followed)."""
    if (folder / "SKILL.md").is_file():
        return [folder]
    try:
        children = sorted(folder.iterdir())
    except OSError:
        return []
    return [c for c in children if not c.name.startswith(".") and (c / "SKILL.md").is_file()]


def _inside(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def _in_worktree(p: Path) -> bool:
    parts = [x.lower() for x in p.parts]
    return any(a == ".claude" and b == "worktrees" for a, b in zip(parts, parts[1:]))


@shared
def projects(home: Path) -> list[Path]:
    """The project folders Claude Code has opened that still exist, each once."""
    found: dict[str, Path] = {}
    home_key = real_key(home)
    for raw in _read_json(home / ".claude.json").get("projects") or {}:
        p = Path(raw)
        if not p.is_dir():
            continue
        p = p.resolve()
        key = real_key(p)
        if key != home_key and not _in_worktree(p) and key not in found:
            found[key] = p
    return list(found.values())


def trusted(home: Path, project: Path) -> bool:
    """True when the project's folder trust was accepted in Claude Code (its hooks and shared settings run)."""
    key = real_key(project)
    entries = _read_json(home / ".claude.json").get("projects") or {}
    return any(isinstance(v, dict) and v.get("hasTrustDialogAccepted") is True and real_key(Path(k)) == key
               for k, v in entries.items())


def _personal(home: Path, project_list: list[Path], seen: set[str]) -> list[Found]:
    root = home / ".claude" / "skills"
    if not root.is_dir():
        return []
    lock = _read_json(home / ".agents" / ".skill-lock.json").get("skills") or {}
    packs = real_key(home / ".agents" / "skills")
    out: list[Found] = []
    for child in sorted(root.iterdir()):
        if child.name.startswith("."):
            continue
        if child.name == "synced" and not (child / "SKILL.md").is_file():
            for account in sorted(c for c in child.iterdir() if c.is_dir()):
                for s in _skill_folders(account):
                    out.append(_personal_found(root, s, {"applies": "global", "via": "claude_ai"}, seen))
            continue
        if not (child / "SKILL.md").is_file():
            continue
        labels: dict = {"applies": "global", "via": "own"}
        if is_link(child):
            target = real_key(child)
            owner = next((p for p in project_list if _inside(target, real_key(p))), None)
            if _inside(target, packs):
                repo = (lock.get(child.name) or lock.get(Path(target).name) or {}).get("source")
                labels = {"applies": "global", "via": "pack", **({"repo": repo} if repo else {})}
            elif owner:
                labels = {"applies": "global", "via": "project_link", "linked_from": str(owner)}
            else:
                labels = {"applies": "global", "via": "link", "linked_to": os.path.realpath(child)}
        out.append(_personal_found(root, child, labels, seen))
    return out


def _personal_found(root: Path, folder: Path, labels: dict, seen: set[str]) -> Found:
    """The ref is the one an import of the personal folder by its path (or as 'library') gives, so a skill
    imported that way keeps its history."""
    seen.add(real_key(folder))
    rel = folder.relative_to(root).as_posix()
    return Found(path=folder, rel=rel, ref=f"{root}#{rel}", origin=labels)


def _plugin_folders(install: Path) -> list[Path]:
    """The skill folders of one installed plugin, per Claude Code's plugin rules."""
    listed = _read_json(install / ".claude-plugin" / "plugin.json").get("skills")
    paths = [listed] if isinstance(listed, str) else [p for p in listed or [] if isinstance(p, str)]
    folders: list[Path] = []
    if (install / "skills").is_dir():
        folders += _skill_folders(install / "skills")
    for p in paths:
        folders += _skill_folders(Path(os.path.normpath(install / p)))
    if not folders and not paths and not (install / "skills").is_dir() and (install / "SKILL.md").is_file():
        folders.append(install)
    unique: dict[str, Path] = {}
    for f in folders:
        unique.setdefault(real_key(f), f)
    return list(unique.values())


@dataclass(frozen=True)
class Plugin:
    id: str                     # <name>@<marketplace>, or <name>@synced
    install: Path
    project: Path | None        # set for a plugin installed for one project
    synced: bool                # synced from the Claude.ai account: on unless switched off
    # Where it is installed: "user" (every project), "project" (one project's shared settings), "local" (one
    # project, this computer only) or "account" (synced from the Claude.ai account).
    scope: str = "user"

    def on_by_default(self) -> bool:
        return self.synced


@shared
def plugins(home: Path) -> list[Plugin]:
    """Every installed plugin, switched on or not: the marketplace installs (installed_plugins.json), then the
    plugins synced from the Claude.ai account (~/.claude/plugins/synced/<account>/<folder>)."""
    out: list[Plugin] = []
    installed = _read_json(home / ".claude" / "plugins" / "installed_plugins.json").get("plugins") or {}
    for plugin_id, entries in sorted(installed.items()):
        for entry in entries if isinstance(entries, list) else [entries]:
            if not isinstance(entry, dict) or not entry.get("installPath"):
                continue
            project = None
            scope = entry.get("scope", "user")
            if scope != "user":
                if not entry.get("projectPath") or not Path(entry["projectPath"]).is_dir():
                    continue
                project = Path(entry["projectPath"]).resolve()
                scope = "local" if scope == "local" else "project"
            out.append(Plugin(plugin_id, Path(entry["installPath"]), project, False, scope))
    root = home / ".claude" / "plugins" / "synced"
    for account in sorted(c for c in root.iterdir() if c.is_dir()) if root.is_dir() else []:
        for install in sorted(c for c in account.iterdir() if c.is_dir() and not c.name.startswith(".")):
            name = _read_json(install / ".claude-plugin" / "plugin.json").get("name") or install.name.split("~")[0]
            out.append(Plugin(f"{name}@synced", install, None, True, "account"))
    return out


@shared
def skill_name(folder: Path) -> str:
    """The skill's name as its SKILL.md gives it, else its folder's name."""
    try:
        name = parse_frontmatter((folder / "SKILL.md").read_text(encoding="utf-8", errors="replace"))[0].get("name")
    except OSError:
        name = None
    return name if isinstance(name, str) and name.strip() else folder.name


def plugin_skill_names(plugin: Plugin) -> list[str]:
    """Each skill's name as its SKILL.md gives it (a skill at the plugin's root sits in a version folder)."""
    return [skill_name(f) for f in _plugin_folders(plugin.install)]


def _switched_on_in(project: Path, plugin_id: str):
    """True or False when the project's own settings switch the plugin, else None (local beats shared)."""
    value = None
    for name in ("settings.json", "settings.local.json"):
        v = (_read_json(project / ".claude" / name).get("enabledPlugins") or {}).get(plugin_id)
        value = v if isinstance(v, bool) else value
    return value


def _plugins(home: Path, project_list: list[Path], seen: set[str]) -> list[Found]:
    """Plugins Claude Code loads: a user plugin unless the user's settings switch it off (synced ones are on by
    default, the rest off) or, when it's off, in the first project whose settings switch it on; a project
    plugin when its project's settings switch it on."""
    enabled = _read_json(home / ".claude" / "settings.json").get("enabledPlugins") or {}
    out: list[Found] = []
    for p in plugins(home):
        if p.project is None:
            if enabled.get(p.id, p.on_by_default()) is True:
                labels: dict = {"applies": "global"}
            else:
                where = next((q for q in project_list if _switched_on_in(q, p.id) is True), None)
                if where is None:
                    continue
                labels = {"applies": "project", "project": str(where)}
        else:
            if _switched_on_in(p.project, p.id) is not True:
                continue
            labels = {"applies": "project", "project": str(p.project)}
        out += _plugin_found(p.install, p.id, labels, seen)
    return out


def _plugin_found(install: Path, plugin_id: str, labels: dict, seen: set[str]) -> list[Found]:
    out: list[Found] = []
    for folder in _plugin_folders(install):
        key = real_key(folder)
        if key in seen:
            continue
        seen.add(key)
        rel = folder.relative_to(install).as_posix()
        rel = "" if rel == "." else rel
        out.append(Found(path=folder, rel=rel, ref=f"plugin:{plugin_id}#{rel}",
                         origin={**labels, "via": "plugin", "plugin": plugin_id}))
    return out


def _project_skills(project_list: list[Path], listed: set[str]) -> list[Found]:
    """Each project's own skills, less folders already listed as personal or plugin skills. A folder two
    projects share (one links to the other's) is listed for each, since each project loads it."""
    out: list[Found] = []
    for project in project_list:
        folder = project / ".claude" / "skills"
        for s in _skill_folders(folder) if folder.is_dir() and not (folder / "SKILL.md").is_file() else []:
            if real_key(s) in listed:
                continue
            rel = s.relative_to(folder).as_posix()
            out.append(Found(path=s, rel=rel, ref=f"project:{project_key(project)}#{rel}",
                             origin={"applies": "project", "project": str(project), "via": "project"}))
    return out


@shared
def find_skills(home: Path | None = None) -> list[Found]:
    """Every skill Claude Code loads for this user, personal ones first so a link claims its target."""
    home = home or Path.home()
    project_list = projects(home)
    seen: set[str] = set()
    return (_personal(home, project_list, seen) + _plugins(home, project_list, seen)
            + _project_skills(project_list, seen))
