"""The projects Claude Code has opened, and what loads in each: read live from Claude Code's own files, nothing kept.

Each project lists its own skills, the personal skills switched off there, the plugins switched the other way there,
the tool servers that start there, its instruction files (CLAUDE.md) and settings files, and when Claude Code last
wrote a session log for it.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from .. import claude_code, mcp_servers, switches
from .skill_inventory import skill_name
from .skill_switch import USER, state_of

MEMORY_FILES = ("CLAUDE.md", "CLAUDE.local.md", ".claude/CLAUDE.md")
SETTINGS_FILES = (".claude/settings.json", ".claude/settings.local.json", ".mcp.json")


def log_folder(home: Path, project: Path) -> Path:
    """Where Claude Code keeps the project's session logs: its path with every other character than a letter or a
    digit turned into '-' (C:\\work\\alpha → C--work-alpha)."""
    return home / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(project))


def last_used(home: Path, project: Path) -> str | None:
    """When Claude Code last wrote a session log for the project (UTC, ISO), or None when it has none."""
    try:
        newest = max((f.stat().st_mtime for f in log_folder(home, project).glob("*.jsonl")), default=None)
    except OSError:
        return None
    return datetime.fromtimestamp(newest, timezone.utc).isoformat(timespec="seconds") if newest else None


def _present(project: Path, names: tuple[str, ...]) -> list[str]:
    return [str(project / n) for n in names if (project / n).is_file()]


class Projects:
    def __init__(self, user_home: Path, plugin_state) -> None:
        self.home = user_home
        self.plugin_state = plugin_state     # PluginSwitch.state

    def list(self) -> dict:
        projects = claude_code.projects(self.home)
        labels = claude_code.project_labels(projects)
        snap = switches.Snapshot(self.home, projects)
        found = claude_code.find_skills(self.home)
        # Switches go by the name in the skill's own file, which can differ from its folder's.
        # Plugin and Claude.ai skills have switches of their own (their plugin; Claude.ai), not skillOverrides.
        names = {f.ref: skill_name(f.path) for f in found if f.origin.get("via") not in ("plugin", "claude_ai")}
        personal = sorted({names[f.ref] for f in found if f.ref in names and f.origin.get("applies") == "global"})
        servers = mcp_servers.inventory(self.home)
        plugins = [(p, *self.plugin_state(snap, p, labels)) for p in claude_code.plugins(self.home)]
        out = []
        for p in projects:
            label = labels[p]
            # A plugin installed for one project brings its skills there too; they show under its plugin.
            own = sorted(names[f.ref] for f in found if f.origin.get("project") and f.ref in names
                         and Path(f.origin["project"]) == p)
            off_here = [n for n in personal
                        if snap.value(snap.user, switches.SKILLS, n) != "off"
                        and snap.effective(p, switches.SKILLS, n) == "off"]
            user_here = [n for n in personal
                         if state_of(snap.value(snap.user, switches.SKILLS, n)) != USER
                         and state_of(snap.effective(p, switches.SKILLS, n)) == USER]
            differ = [{"id": pl.id, "on": not on} for pl, on, differs in plugins if label in differs]
            only_here = [pl.id for pl, _, _ in plugins if pl.project is not None and pl.project == p]
            starting = sorted({s.name for s in servers.servers if servers.state(s, p) == mcp_servers.ON})
            out.append({
                "path": str(p), "name": label, "last_used": last_used(self.home, p),
                "skills": own, "skills_off": off_here, "skills_user": user_here,
                "plugins_differ": differ, "plugins_own": only_here,
                "servers_on": starting,
                "memory": _present(p, MEMORY_FILES), "settings": _present(p, SETTINGS_FILES),
            })
        out.sort(key=lambda r: r["last_used"] or "", reverse=True)
        return {"projects": out, "user_memory": _present(self.home / ".claude", ("CLAUDE.md",))}
