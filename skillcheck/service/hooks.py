"""The Hooks page: every hook Claude Code runs on this computer, read live, with notes about each command; and,
for hooks in your settings and your projects', turning one off, putting it back, and editing its command or timeout.

Rules, from code.claude.com/docs (hooks reference, settings), checked 2026-12-16: hooks come from your settings, each
project's shared and local settings, managed settings and enabled plugins (hooks/hooks.json), and all of them run;
none overrides another. `disableAllHooks: true` in a settings file stops them (not managed ones). There is no switch
for one hook, so turning one off takes it out of its settings file; skillcheck keeps it and can put it back.

Every write goes through the guarded settings writer (via the switch log), which refuses when the event's list
changed since it was read. A key or password spotted in a command never leaves the engine: commands are masked,
such a hook can't be edited here, and this page's changes are never returned as raw settings values.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .. import claude_code, hook_purpose, hook_risks, plugin_details, switches
from ..shared_reads import shared
from .protocol import ApiError
from .settings_files import MANAGED, MANAGED_FILE, YOURS, settings_files, yours
from .settings_files import read as _read
from .store import Store, new_id, now
from .switch_log import SwitchLog

PLUGIN = "plugin"
SECTION = "hooks"
DETAIL = {"http": "url", "prompt": "prompt", "agent": "prompt"}
EDITABLE_TYPES = {"command": "command", "prompt": "prompt"}
MAX_TIMEOUT = 3600


def fingerprint(hook: dict) -> str:
    """A hook's version, so a change names exactly the hook the page showed (its text there may be masked)."""
    return hashlib.sha256(json.dumps(hook, sort_keys=True).encode("utf-8")).hexdigest()[:16]


class Hooks:
    def __init__(self, store: Store, user_home: Path, plugin_state, log: SwitchLog,
                 managed_file: Path = MANAGED_FILE) -> None:
        self.store = store
        self.home = user_home
        self.plugin_state = plugin_state        # PluginSwitch.state
        self.log = log
        self.managed_file = managed_file

    # ------------------------------------------------------------------ reading
    @shared
    def list(self) -> dict:
        rows, disabled, managed_only = [], [], False
        reader = hook_purpose.Reader()
        for file, data, scope, project, name, root, about, extra in self._sources():
            if root is None:
                if data.get("disableAllHooks") is True:
                    disabled.append({"file": str(file), "scope": scope, "project_name": name})
                managed_only = managed_only or (scope == MANAGED and data.get("allowManagedHooksOnly") is True)
            rows += [{**r, **extra} for r in _rows(data.get(SECTION), file, scope, project, name, self.home, root,
                                                   reader, about)]
        aside = [_aside_view(a) for a in self.store.all(
            "SELECT * FROM hooks_aside WHERE restored_at IS NULL ORDER BY at DESC, rowid DESC")]
        return {"hooks": rows, "disabled_by": disabled, "managed_only": managed_only, "aside": aside}

    def source(self, hook_id: str) -> dict:
        """One hook as the list shows it, with its own settings entry and the script files it runs that are there,
        for its side panel."""
        try:
            file, event, group, index = hook_id.rsplit("#", 3)
            place = (int(group), int(index))
        except ValueError:
            raise ApiError("That isn't a hook skillcheck listed.") from None
        reader = hook_purpose.Reader()
        for path, data, scope, project, name, root, about, extra in self._sources(states=False):
            if str(path) != file:
                continue
            groups = data.get(SECTION, {}).get(event) if isinstance(data.get(SECTION), dict) else None
            g = groups[place[0]] if isinstance(groups, list) and 0 <= place[0] < len(groups) else None
            hooks = g.get("hooks") if isinstance(g, dict) else None
            h = hooks[place[1]] if isinstance(hooks, list) and 0 <= place[1] < len(hooks) else None
            if not isinstance(h, dict):
                break
            return self._entry(h, event, g, place, (path, scope, project, name, root, about, extra), reader)
        raise ApiError("That hook is no longer there. Refresh the list.")

    def entries(self, states: bool = False):
        """Every hook as source() gives it, read in one pass over the settings files and plugins."""
        reader = hook_purpose.Reader()
        for where in self._sources(states):
            events = where[1].get(SECTION)
            for event, groups in events.items() if isinstance(events, dict) else []:
                for gi, g in enumerate(groups if isinstance(groups, list) else []):
                    hooks = g.get("hooks") if isinstance(g, dict) else None
                    for hi, h in enumerate(hooks if isinstance(hooks, list) else []):
                        if isinstance(h, dict):
                            yield self._entry(h, event, g, (gi, hi), (where[0], *where[2:]), reader)

    def _entry(self, h: dict, event: str, g: dict, place: tuple[int, int], where: tuple,
               reader: hook_purpose.Reader) -> dict:
        path, scope, project, name, root, about, extra = where
        row = _row(h, event, _matcher(g), place, path, scope, project, name, self.home, root)
        row = {**row, **_why(h, row, self.home, project, root, reader, about), **extra}
        command = hook_risks.command_line(h) if row["type"] == "command" else ""
        scripts = [s for _, s in hook_risks.script_paths(command, self.home, project, root)] if command else []
        return {"row": row, "hook": h, "scripts": [s for s in scripts if s.is_file()], "plugin_root": root}

    def _sources(self, states: bool = True):
        """Each hooks section skillcheck reads: (file, its data, scope, project, project name, plugin folder or None,
        (hooks-file description, plugin description), fields a plugin's rows add). Without `states`, a plugin's
        on/off state, the slow part, is left out."""
        projects = claude_code.projects(self.home)
        labels = claude_code.project_labels(projects)
        for file, scope, project, name in settings_files(self.home, self.managed_file):
            yield file, _read(file), scope, project, name, None, ("", ""), {}
        snap = switches.Snapshot(self.home, projects)
        for plugin in claude_code.plugins(self.home):
            on, differs = self.plugin_state(snap, plugin, labels) if states else (None, [])
            manifest = claude_code._read_json(plugin.install / ".claude-plugin" / "plugin.json")
            name = labels.get(plugin.project, "") if plugin.project else ""
            extra = {"plugin": plugin.id, "plugin_on": on, "plugin_differs": differs, "family": plugin.id}
            for file, data in plugin_details.hook_files(plugin.install, manifest):
                about = (_text(data.get("description")), _text(manifest.get("description")))
                yield file, data, PLUGIN, plugin.project, name, plugin.install, about, extra

    def _yours(self, file: str) -> tuple[Path, Path | None]:
        """The settings file a change names, if it is yours or a project's: never managed or a plugin's."""
        found = yours(self.home, file, self.managed_file)
        return found.file, found.project

    def _locate(self, file: str, event: str, group: int, index: int, version: str) -> tuple:
        """The settings file, its project, the event's list and the hook a change names, checked against now."""
        path, project = self._yours(file)
        groups = _event(path, event)
        hook = None
        if 0 <= group < len(groups) and isinstance(groups[group], dict):
            hooks = groups[group].get("hooks")
            if isinstance(hooks, list) and 0 <= index < len(hooks):
                hook = hooks[index]
        if not isinstance(hook, dict) or fingerprint(hook) != version:
            raise ApiError("That hook was changed outside skillcheck since the page was read, so nothing was "
                           "changed. Look at it again.")
        return path, project, groups, hook

    # ------------------------------------------------------------------ changing
    def turn_off(self, file: str, event: str, group: int, index: int, version: str) -> dict:
        path, project, groups, hook = self._locate(file, event, group, index, version)
        text = f"Turned off a {event} hook"
        change = self.log.write(SECTION, event, path, project, _without(groups, group, index) or None, groups, [text])
        self.store.insert("hooks_aside", {
            "id": new_id("ha"), "file": str(path), "project": str(project or ""), "event": event,
            "matcher": _matcher(groups[group]), "hook_text": json.dumps(hook), "change_id": change["id"],
            "at": now()})
        return {"change_id": change["id"], "text": text}

    def put_back(self, aside_id: str) -> dict:
        row = self.store.one("SELECT * FROM hooks_aside WHERE id = ? AND restored_at IS NULL", aside_id)
        if not row:
            raise ApiError("There is no such hook to put back.")
        path, project = self._yours(row["file"])
        event, text = row["event"], f"Put back a {row['event']} hook"
        groups = _event(path, event)
        current = groups if switches.entry(path, SECTION, event) is not None else None
        change = self.log.write(SECTION, event, path, project,
                                _with(groups, row["matcher"], json.loads(row["hook_text"])), current, [text])
        self.store.update("hooks_aside", aside_id, {"restored_at": now(), "restore_change_id": change["id"]})
        return {"change_id": change["id"], "text": text}

    def edit(self, file: str, event: str, group: int, index: int, version: str, changes: dict) -> dict:
        path, project, groups, hook = self._locate(file, event, group, index, version)
        field = EDITABLE_TYPES.get(str(hook.get("type", "command")))
        if not field:
            raise ApiError("Only command and prompt hooks are edited here.")
        if field == "command" and hook_risks.exec_form(hook):
            raise ApiError("This hook lists its program and arguments apart, so it isn't edited here. Edit its "
                           "settings file instead.")
        if hook_risks.has_secret(str(hook.get(field, ""))):
            raise ApiError(f"This hook's {field} holds a key or password, shown masked, so it isn't edited here. "
                           "Move the key into an environment variable first.")
        updated = _edited(hook, field, changes)
        new = [{**g, "hooks": [updated if hi == index else h for hi, h in enumerate(g["hooks"])]}
               if gi == group else g for gi, g in enumerate(groups)]
        text = f"Edited a {event} hook"
        change = self.log.write(SECTION, event, path, project, new, groups, [text])
        return {"change_id": change["id"], "text": text}

    def undo(self, change_id: str) -> dict:
        """Undo one of this page's changes. Returns no settings values: a hook's command may hold a secret."""
        row = self.store.one("SELECT * FROM switch_changes WHERE id = ? AND section = ?", change_id, SECTION)
        if not row:
            raise ApiError("There is no such change to undo.")
        self.log.undo(change_id)
        for a in self.store.all("SELECT id FROM hooks_aside WHERE change_id = ?", change_id):
            self.store.delete("hooks_aside", a["id"])
        for a in self.store.all("SELECT id FROM hooks_aside WHERE restore_change_id = ?", change_id):
            self.store.update("hooks_aside", a["id"], {"restored_at": None, "restore_change_id": None})
        return {"change_id": change_id, "text": "Undone"}


def _event(path: Path, event: str) -> list:
    """The event's list of matcher groups in the file now ([] when it has none)."""
    try:
        hooks = switches.read(path).get(SECTION)
    except switches.SettingsError as e:
        raise ApiError(str(e)) from e
    groups = hooks.get(event) if isinstance(hooks, dict) else None
    return groups if isinstance(groups, list) else []


def _matcher(group) -> str:
    value = group.get("matcher") if isinstance(group, dict) else None
    return value if isinstance(value, str) else ""


def _text(value) -> str:
    return value if isinstance(value, str) else ""


def _rows(events, file: Path, scope: str, project: Path | None, project_name: str, home: Path,
          plugin_root: Path | None, reader: hook_purpose.Reader, about: tuple[str, str] = ("", "")) -> list[dict]:
    out = []
    for event, groups in events.items() if isinstance(events, dict) else []:
        for gi, g in enumerate(groups if isinstance(groups, list) else []):
            hooks = g.get("hooks") if isinstance(g, dict) else None
            for hi, h in enumerate(hooks if isinstance(hooks, list) else []):
                if isinstance(h, dict):
                    row = _row(h, event, _matcher(g), (gi, hi), file, scope, project, project_name, home,
                               plugin_root)
                    out.append({**row, **_why(h, row, home, project, plugin_root, reader, about)})
    return out


def _row(h: dict, event: str, matcher: str, place: tuple[int, int], file: Path, scope: str, project: Path | None,
         project_name: str, home: Path, plugin_root: Path | None) -> dict:
    kind = str(h.get("type", "command"))
    command = hook_risks.command_line(h) if kind == "command" else ""
    exec_form = kind == "command" and hook_risks.exec_form(h)
    if kind in DETAIL:
        detail = str(h.get(DETAIL[kind], ""))
    elif kind == "mcp_tool":
        detail = f"{h.get('server', '')} → {h.get('tool', '')}"
    else:
        detail = ""
    notes = hook_risks.notes(event, matcher, command, home, project, plugin_root) if command else []
    field = EDITABLE_TYPES.get(kind)
    # The editor starts from the masked text, so a hook whose edited field masking changes is never editable.
    secret = bool(field) and hook_risks.has_secret(str(h.get(field, "")))
    timeout = h.get("timeout")
    return {
        "id": f"{file}#{event}#{place[0]}#{place[1]}", "event": event, "matcher": matcher, "type": kind,
        "command": hook_risks.masked(command), "detail": hook_risks.masked(detail),
        "timeout": timeout if isinstance(timeout, (int, float)) and not isinstance(timeout, bool) else None,
        "async": h.get("async") is True, "status_message": str(h.get("statusMessage", "") or ""),
        "condition": str(h.get("if", "") or ""),
        "file": str(file), "group": place[0], "index": place[1], "version": fingerprint(h),
        "scope": scope, "project": str(project or ""), "project_name": project_name,
        "plugin": "", "plugin_on": None, "plugin_differs": [], "notes": notes, "exec_form": exec_form,
        # The editor changes one field: in exec form that would leave the arguments behind.
        "editable": scope in YOURS and kind in EDITABLE_TYPES and not secret and not exec_form,
        "can_turn_off": scope in YOURS,
    }


def _why(h: dict, row: dict, home: Path, project: Path | None, plugin_root: Path | None,
         reader: hook_purpose.Reader, about: tuple[str, str]) -> dict:
    """Why the hook is there, the script it runs and that script's folder family; any key in them masked."""
    command = hook_risks.command_line(h) if row["type"] == "command" else ""
    scripts = [p for _, p in hook_risks.script_paths(command, home, project, plugin_root)] if command else []
    found = [p for p in scripts if p.is_file()]
    prompt = str(h.get("prompt", "")) if row["type"] in hook_purpose.PROMPT_KINDS else ""
    words, source = hook_purpose.purpose(row["type"], prompt, found, reader, *about, row["status_message"])
    script = (found or scripts)[0] if scripts else None
    return {"purpose": hook_risks.masked(words), "purpose_from": source,
            "script": hook_risks.masked(str(script)) if script else "",
            "family": hook_risks.masked(hook_purpose.family(script, home)) if script else ""}


def _without(groups: list, group: int, index: int) -> list:
    """The event's groups without one hook; a group left with no hooks goes too."""
    out = []
    for gi, g in enumerate(groups):
        if gi != group:
            out.append(g)
            continue
        rest = [h for hi, h in enumerate(g["hooks"]) if hi != index]
        if rest:
            out.append({**g, "hooks": rest})
    return out


def _with(groups: list, matcher: str, hook: dict) -> list:
    """The hook added to the first group with its matcher, or in a new group at the end."""
    for gi, g in enumerate(groups):
        if isinstance(g, dict) and _matcher(g) == matcher and isinstance(g.get("hooks"), list):
            return [*groups[:gi], {**g, "hooks": [*g["hooks"], hook]}, *groups[gi + 1:]]
    return [*groups, {"matcher": matcher, "hooks": [hook]} if matcher else {"hooks": [hook]}]


def _edited(hook: dict, field: str, changes) -> dict:
    """The hook with the edit applied: its command or prompt (not empty), and its timeout in seconds (None: the
    default, so the key is removed)."""
    if not isinstance(changes, dict) or not ({field, "timeout"} & set(changes)):
        raise ApiError("Nothing to change.")
    out = dict(hook)
    if field in changes:
        text = changes[field]
        if not isinstance(text, str) or not text.strip():
            raise ApiError(f"The {field} can't be empty.")
        out[field] = text
    if "timeout" in changes:
        t = changes["timeout"]
        if t is None:
            out.pop("timeout", None)
        elif isinstance(t, bool) or not isinstance(t, int) or not 1 <= t <= MAX_TIMEOUT:
            raise ApiError(f"The timeout is a whole number of seconds from 1 to {MAX_TIMEOUT}, or empty for the "
                           "default.")
        else:
            out["timeout"] = t
    return out


def _aside_view(row: dict) -> dict:
    hook = json.loads(row["hook_text"])
    kind = str(hook.get("type", "command"))
    text = hook_risks.command_line(hook) if kind == "command" else hook.get(DETAIL.get(kind, ""), "")
    return {"id": row["id"], "event": row["event"], "matcher": row["matcher"], "file": row["file"], "type": kind,
            "text": hook_risks.masked(str(text or "")), "at": row["at"]}
