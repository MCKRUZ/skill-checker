"""Switch a whole plugin on or off, everywhere or in one project, through Claude Code's own command
(`claude plugin enable|disable <id> --scope user|local`), which applies its scope rules and refuses plugins an
organization requires. Undo puts the settings entry back exactly as it was.

Everywhere is the user's ~/.claude/settings.json; one project is that project's .claude/settings.local.json,
which stays on this machine. A plugin installed for one project switches only there.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from .. import claude_code, plugin_details, runner, switches
from .protocol import ApiError
from .skill_switch import EVERYWHERE, REOPEN, TURNS, same_key
from .switch_log import SwitchLog

SYNCED_WARNING = ("This plugin is synced from your Claude.ai account. The Claude desktop app may load it even when "
                  "it is switched off here (it has loaded design@synced while Claude Code's settings had it off). "
                  "Terminal sessions follow the switch; in the desktop app, use its own plugin settings.")

Cli = Callable[[list[str], Path], tuple[int, dict]]


def run_claude(args: list[str], cwd: Path) -> tuple[int, dict]:
    exe = runner.which("claude")
    if not exe:
        raise ApiError("Claude Code's `claude` command isn't on this computer's PATH, so plugins can't be switched.")
    done = runner.run([exe, *args], timeout=120, cwd=str(cwd), shims=False)
    if done.timed_out:
        raise ApiError("Claude Code's plugin command didn't answer within 2 minutes.")
    try:
        out = json.loads(done.stdout.strip().splitlines()[-1]) if done.stdout.strip() else {}
    except ValueError:
        out = {"message": (done.stdout or done.stderr).strip()[-400:]}
    if not out.get("message") and done.stderr.strip():
        out["message"] = done.stderr.strip()[-400:]
    return done.rc, out


class PluginSwitch:
    def __init__(self, log: SwitchLog, user_home: Path, cli: Cli | None = None) -> None:
        self.log = log
        self.home = user_home
        self.cli = cli or run_claude

    def _find(self, plugin_id: str) -> claude_code.Plugin:
        found = next((p for p in claude_code.plugins(self.home) if p.id == plugin_id), None)
        if not found:
            raise ApiError(f"No installed plugin is called {plugin_id}.")
        return found

    @staticmethod
    def _name(labels: dict[Path, str], project: Path | None) -> str:
        """A project-only plugin's project, named as the project pickers name it."""
        if project is None:
            return ""
        key = claude_code.project_key(project)
        return next((n for p, n in labels.items() if claude_code.project_key(p) == key), claude_code.project_label(project))

    @staticmethod
    def _on(snap: switches.Snapshot, p: claude_code.Plugin, project: Path | None) -> bool:
        return snap.effective(project, switches.PLUGINS, p.id, p.on_by_default()) is True

    def state(self, snap: switches.Snapshot, p: claude_code.Plugin, labels: dict[Path, str]) -> tuple[bool, list[str]]:
        """Whether the plugin is on (in its own project, for a project-only plugin), and the projects (by display
        name) where it is switched the other way."""
        if p.project is not None:
            return self._on(snap, p, p.project), []
        on = self._on(snap, p, None)
        return on, [labels[q] for q in snap.projects if self._on(snap, p, q) != on]

    # ------------------------------------------------------------------ what the Plugins page shows
    def list(self, rows: list[dict]) -> list[dict]:
        projects = claude_code.projects(self.home)
        snap = switches.Snapshot(self.home, projects)
        labels = claude_code.project_labels(projects)
        by_plugin: dict[str, list[dict]] = {}
        for r in rows:
            o = r.get("origin") or {}
            if o.get("via") == "plugin":
                by_plugin.setdefault(o.get("plugin", ""), []).append({"id": r["id"], "name": r["name"]})
        out = []
        for p in claude_code.plugins(self.home):
            on, differs = self.state(snap, p, labels)
            name, _, market = p.id.partition("@")
            out.append({"id": p.id, "name": name, "marketplace": market, "synced": p.synced,
                        "project": str(p.project or ""), "project_name": self._name(labels, p.project), "scope": p.scope, "on": on, "differs_in": differs,
                        "skills": by_plugin.get(p.id, []), "skill_names": claude_code.plugin_skill_names(p),
                        "warning": SYNCED_WARNING if p.synced else "",
                        "details": plugin_details.details(p, self.home),
                        "changes": self.log.for_name(switches.PLUGINS, p.id)})
        return out

    # ------------------------------------------------------------------ planning
    def plan(self, plugin_id: str, turn: str, scope: str) -> dict:
        if turn not in TURNS:
            raise ApiError("Unknown switch")
        p = self._find(plugin_id)
        projects = claude_code.projects(self.home)
        if scope == EVERYWHERE:
            if p.project is not None:
                raise ApiError(f"{plugin_id} is installed for the project {claude_code.project_label(p.project)} only; switch it there.")
            project, file = None, switches.user_file(self.home)
        else:
            project = next((q for q in projects if same_key(q, scope)), None)
            if project is None:
                raise ApiError("Pick one of the projects Claude Code has opened.")
            if p.project is not None and not same_key(p.project, project):
                raise ApiError(f"{plugin_id} is installed for the project {claude_code.project_label(p.project)}, not {claude_code.project_label(project)}.")
            file = switches.project_files(project)[1]
        try:
            switches.read(file)
        except switches.SettingsError as e:
            raise ApiError(str(e)) from e
        snap = switches.Snapshot(self.home, projects)
        where = "everywhere" if project is None else f"in {claude_code.project_label(project)}"
        if self._on(snap, p, project) == (turn == "on"):
            raise ApiError(f"{plugin_id} is already {turn} {where}.")
        texts = [f"Switch the plugin {plugin_id} {turn} {where}: Claude Code's own command writes "
                 f'"{plugin_id}": {"true" if turn == "on" else "false"} into {file}.',
                 f"That switches {turn} its skills: {', '.join(claude_code.plugin_skill_names(p)) or 'none'}."]
        notes = [REOPEN]
        if p.synced:
            notes.append(SYNCED_WARNING)
        if project is not None and switches.needs_git_ignore(project):
            notes.append(f"Nothing ignores {file.name} in this project's git repo yet, so skillcheck will tell git "
                         "on this computer alone to ignore it (.git/info/exclude). Nothing committed changes.")
        return {"plugin": p, "project": project, "file": file, "texts": texts, "notes": notes,
                "before": snap.value(file, switches.PLUGINS, plugin_id)}

    def preview(self, plugin_id: str, turn: str, scope: str) -> dict:
        base = {"plugin_id": plugin_id, "turn": turn, "scope": scope}
        try:
            plan = self.plan(plugin_id, turn, scope)
        except ApiError as e:
            return {**base, "allowed": False, "reason": str(e), "steps": [], "notes": []}
        return {**base, "allowed": True, "reason": "", "steps": plan["texts"], "notes": plan["notes"]}

    def apply(self, job, plugin_id: str, turn: str, scope: str, batch: str | None = None) -> dict:
        plan = self.plan(plugin_id, turn, scope)
        for text in plan["texts"]:
            job.step(text)
        texts = list(plan["texts"])
        project = plan["project"]
        if project is not None:
            done = switches.keep_out_of_git(project)
            texts += [done] if done else []
        verb = "enable" if turn == "on" else "disable"
        code, out = self.cli(["plugin", verb, plugin_id, "--scope", "user" if project is None else "local",
                              "--json"], project or self.home)
        if code != 0 or out.get("outcome", "ok") != "ok":
            raise ApiError(f"Claude Code didn't switch {plugin_id}: {out.get('message') or 'no reason given'}")
        after = switches.entry(plan["file"], switches.PLUGINS, plugin_id)
        return self.log.record(switches.PLUGINS, plugin_id, plan["file"], project, plan["before"], after, texts, batch)
