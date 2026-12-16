"""The Permissions page: every allow, ask and deny rule in every settings file, read live, with notes on each; and
adding or removing a rule in your settings file or a project's, through the guarded settings writer, with Undo.

Rules (code.claude.com/docs/en/permissions): the lists of all settings files apply together; a deny rule wins over
ask and allow, and ask over allow, wherever each is written. So an allow rule that a deny rule at the same place
repeats never applies.

A key written in a rule never leaves the engine: rules are masked, a rule holding a key can't be added here, and
this page's changes are never returned as raw settings values.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from .. import permission_rules, switches
from ..hook_risks import has_secret
from ..mcp_risks import PROBLEM
from .protocol import ApiError
from .settings_files import LOCAL, MANAGED_FILE, PROJECT, YOURS, SettingsFile, key, settings_files, yours
from .settings_files import read as _read
from .store import Store
from .switch_log import MINE, SwitchLog

SECTION = "permissions"
LISTS = permission_rules.LISTS
SHOWN_KEYS = ("defaultMode", "additionalDirectories")


def fingerprint(rule: str) -> str:
    return hashlib.sha256(rule.encode("utf-8")).hexdigest()[:16]


class Permissions:
    def __init__(self, store: Store, user_home: Path, log: SwitchLog, managed_file: Path = MANAGED_FILE) -> None:
        self.store = store
        self.home = user_home
        self.log = log
        self.managed_file = managed_file

    # ------------------------------------------------------------------ reading
    def list(self) -> dict:
        """Each settings file that has permissions, with its counts and only the rules that have notes: the full
        lists can run to thousands of rules, so get() sends one file's."""
        out = [{**{k: v for k, v in view.items() if k != "rules"},
                "counts": {k: len(view["rules"][k]) for k in LISTS},
                "flagged": [{**r, "list": k} for k in LISTS for r in view["rules"][k] if r["notes"]]}
               for view in self._views()]
        recent = self.store.all("SELECT id, texts_json, file, at FROM switch_changes WHERE section = ? AND "
                                "source = ? AND undone_at IS NULL ORDER BY at DESC, rowid DESC LIMIT 10", SECTION, MINE)
        return {"files": out, "user_file": str(switches.user_file(self.home)),
                "recent": [{"change_id": r["id"], "text": "; ".join(r["texts"] or []), "file": r["file"],
                            "at": r["at"]} for r in recent]}

    def get(self, file: str) -> dict:
        """One settings file's rules, every one, with notes."""
        view = next((v for v in self._views() if key(v["file"]) == key(file)), None)
        if view is None:
            raise ApiError("That settings file has no permissions now. Look at the list again.")
        return view

    def _views(self) -> list[dict]:
        files = [(f, _read(f.file)) for f in settings_files(self.home, self.managed_file)]
        files = [(f, data, _lists(data)) for f, data in files]
        wide = {k: set() for k in LISTS}           # the rules that apply in every project
        by_project: dict[str, dict[str, set]] = {}
        for f, _, lists in files:
            here = wide if f.project is None else by_project.setdefault(str(f.project), {k: set() for k in LISTS})
            for k in LISTS:
                here[k] |= {r for r in lists[k] if isinstance(r, str)}
        out = []
        for f, data, lists in files:
            perm = data.get(SECTION)
            if isinstance(perm, dict):
                place = {k: wide[k] | by_project.get(str(f.project), {}).get(k, set()) for k in LISTS}
                out.append(_file_view(f, lists, perm, place))
        return out

    def _current(self, file: str, kind: str) -> tuple[SettingsFile, list, object]:
        """The file, the list's rules ([] when it has none) and the value as written (None when the key is missing):
        the guarded writer checks the file still holds exactly that."""
        if kind not in LISTS:
            raise ApiError("The list is allow, ask or deny.")
        found = yours(self.home, file, self.managed_file)
        current = _read(found.file).get(SECTION)
        raw = current.get(kind) if isinstance(current, dict) else None
        return found, raw if isinstance(raw, list) else [], raw

    # ------------------------------------------------------------------ changing
    def add(self, file: str, kind: str, rule: str) -> dict:
        found, rules, raw = self._current(file, kind)
        rule = rule.strip()
        if has_secret(rule):
            raise ApiError("That rule holds a key or password; skillcheck won't write it into a settings file.")
        if not permission_rules.parse(rule)[0]:
            raise ApiError("Write a rule as Tool or Tool(…), for example Bash(npm test) or Read(src/**).")
        problem = next((n for n in permission_rules.notes(kind, rule) if n["level"] == PROBLEM), None)
        if problem:
            raise ApiError(problem["text"])
        if rule in rules:
            raise ApiError(f"The {kind} list already has that rule.")
        text = f"Added {rule} to {kind}"
        change = self.log.write(SECTION, kind, found.file, found.project, [*rules, rule], raw, [text])
        return {"change_id": change["id"], "text": text}

    def remove(self, file: str, kind: str, index: int, version: str) -> dict:
        found, rules, raw = self._current(file, kind)
        if not 0 <= index < len(rules) or not isinstance(rules[index], str) or fingerprint(rules[index]) != version:
            raise ApiError("That rule was changed outside skillcheck since the page was read, so nothing was "
                           "changed. Look at it again.")
        rest = [r for i, r in enumerate(rules) if i != index]
        text = f"Removed {permission_rules.shown(rules[index])} from {kind}"
        change = self.log.write(SECTION, kind, found.file, found.project, rest or None, raw, [text])
        return {"change_id": change["id"], "text": text}

    def undo(self, change_id: str) -> dict:
        """Undo one of this page's changes. Returns no settings values: a rule may hold a key."""
        row = self.store.one("SELECT * FROM switch_changes WHERE id = ? AND section = ?", change_id, SECTION)
        if not row:
            raise ApiError("There is no such change to undo.")
        self.log.undo(change_id)
        return {"change_id": change_id, "text": "Undone"}


def _lists(data: dict) -> dict[str, list]:
    perm = data.get(SECTION)
    perm = perm if isinstance(perm, dict) else {}
    return {k: perm[k] if isinstance(perm.get(k), list) else [] for k in LISTS}


def _file_view(f: SettingsFile, lists: dict[str, list], perm: dict, place: dict[str, set]) -> dict:
    rules: dict[str, list] = {}
    for kind in LISTS:
        seen: set[str] = set()
        rows = []
        for i, raw in enumerate(lists[kind]):
            rule = raw if isinstance(raw, str) else str(raw)
            notes = permission_rules.notes(kind, rule)
            if rule in seen:
                notes.append({"level": "review", "code": "duplicate", "text": "The same rule is listed above."})
            elif kind == "allow" and rule in place["deny"]:
                notes.append({"level": "review", "code": "denied_too",
                              "text": "A deny rule says the same, so this one never applies."})
            elif kind == "allow" and rule in place["ask"]:
                notes.append({"level": "review", "code": "asked_too",
                              "text": "An ask rule says the same, so Claude still asks."})
            elif kind == "ask" and rule in place["deny"]:
                notes.append({"level": "review", "code": "denied_too",
                              "text": "A deny rule says the same, so this one never applies."})
            seen.add(rule)
            rows.append({"rule": permission_rules.shown(rule), "index": i, "version": fingerprint(rule),
                         "notes": notes})
        rules[kind] = rows
    other = sorted(k for k in perm if k not in LISTS and k not in SHOWN_KEYS)
    mode = perm.get("defaultMode")
    mode_notes = []
    if mode in ("auto", "bypassPermissions") and f.scope in (PROJECT, LOCAL):
        mode_notes.append({"level": "review", "code": "mode_ignored",
                           "text": "Claude Code ignores this mode in a project's file; it works only in your own "
                                   "or your organization's."})
    elif mode == "bypassPermissions":
        mode_notes.append({"level": "review", "code": "bypass",
                           "text": "Claude never asks before anything, including changes to .git and .claude. The "
                                   "docs advise it only inside a container or virtual machine."})
    dirs = perm.get("additionalDirectories")
    return {
        "file": str(f.file), "scope": f.scope, "project": str(f.project or ""), "project_name": f.project_name,
        "editable": f.scope in YOURS, "default_mode": mode if isinstance(mode, str) else "",
        "mode_notes": mode_notes,
        "directories": [d for d in dirs if isinstance(d, str)] if isinstance(dirs, list) else [],
        "other": other, "rules": rules,
    }
