"""Every change to a skill or plugin switch: the ones skillcheck made, which can be undone, and the ones it saw
made elsewhere (Claude Code's /skills menu, a hand edit, a pulled commit). Usage history reads them in time
order, so a run is matched against the switches in force when it ran.

Tool-server switches are logged here too, for Undo only: each puts one name into a list or takes it out (`keys`
is the list's key path, before/after say whether the name was in it), and one switch over several projects
shares a `batch`, so it is undone as one.

The settings files stay the truth for what is on now; this log only says since when.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .. import switches
from .protocol import ApiError
from .store import Store, new_id

MINE, SEEN = "skillcheck", "seen"
ALWAYS = "0001-01-01T00:00:00Z"     # switches found on the first look: in force for all of the history


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class SwitchLog:
    def __init__(self, store: Store, backups: Path) -> None:
        self.store = store
        self.backups = backups

    def record(self, section: str, name: str, file: Path, project: Path | None, before, after,
               texts: list[str], batch: str | None = None) -> dict:
        return self.store.insert("switch_changes", {
            "id": new_id("sw"), "section": section, "name": name, "file": str(file),
            "project": str(project or ""), "before": before, "after": after, "source": MINE, "texts": texts,
            "at": utc_now(), "batch": batch})

    def write(self, section: str, name: str, file: Path, project: Path | None, value, expect,
              texts: list[str], batch: str | None = None) -> dict:
        try:
            switches.write(file, section, name, value, expect, self.backups / new_id("bak"))
        except (switches.SettingsError, OSError) as e:
            raise ApiError(str(e)) from e
        return self.record(section, name, file, project, expect, value, texts, batch)

    def write_many(self, section: str, name: str, writes: list[dict], texts: list[str],
                   batch: str | None) -> list[dict]:
        """One switch's entries in several files (`file`, `project`, `value`, `expect` each), written in turn. With
        more than one they need a `batch`; if a later write fails, what was written is put back first."""
        rows: list[dict] = []
        try:
            for w in writes:
                rows.append(self.write(section, name, w["file"], w["project"], w["value"], w["expect"], texts, batch))
        except ApiError as failed:
            if rows:
                try:
                    self.undo(rows[0]["id"])
                except ApiError as stuck:
                    raise ApiError(f"{failed} The part already written couldn't be put back: {stuck}") from failed
            raise
        return rows

    def set_members(self, edits: list[dict], batch: str) -> list[dict]:
        """Tool-server switches: each edit puts `name` into the list at `keys` in `file`, or takes it out
        (`member`). Each file is written once; if a later file fails, what was written is put back first."""
        rows: list[dict] = []
        try:
            for file, group in _by_file(edits):
                try:
                    switches.set_members(file, [(e["keys"], e["name"], e["member"], not e["member"]) for e in group],
                                         self.backups / new_id("bak"))
                except (switches.SettingsError, OSError) as err:
                    raise ApiError(str(err)) from err
                at = utc_now()
                rows += [self.store.insert("switch_changes", {
                    "id": new_id("sw"), "section": e["section"], "name": e["name"], "file": str(file),
                    "project": str(e["project"] or ""), "before": not e["member"], "after": e["member"],
                    "source": MINE, "texts": e["texts"], "at": at, "keys": list(e["keys"]), "batch": batch})
                    for e in group]
        except ApiError as failed:
            if rows:
                try:
                    self.undo(rows[0]["id"])
                except ApiError as stuck:
                    raise ApiError(f"{failed} The part already written couldn't be put back: {stuck}") from failed
            raise
        return rows

    def undo(self, change_id: str) -> dict:
        """Put the change back; a change that is part of a batch is put back with the rest of its batch."""
        change = self.store.one("SELECT * FROM switch_changes WHERE id = ?", change_id)
        if not change or change["source"] != MINE or change["undone_at"]:
            raise ApiError("There is no such change to undo.")
        group = self.store.all("SELECT * FROM switch_changes WHERE batch = ? AND undone_at IS NULL "
                               "ORDER BY at DESC, rowid DESC", change["batch"]) if change.get("batch") else [change]
        ids = {c["id"] for c in group}
        for c in group:
            # Times are whole seconds; within one second, the order the rows were written says which is later.
            later = self.store.all("SELECT id FROM switch_changes WHERE file = ? AND section = ? AND name = ? "
                                   "AND COALESCE(keys_json, '') = ? AND undone_at IS NULL AND source = ? AND "
                                   "(at > ? OR (at = ? AND rowid > (SELECT rowid FROM switch_changes WHERE id = ?)))",
                                   c["file"], c["section"], c["name"], json.dumps(c["keys"]) if c.get("keys") else "",
                                   MINE, c["at"], c["at"], c["id"])
            if any(r["id"] not in ids for r in later):
                raise ApiError("Undo the later change to the same switch first.")
        for file, rows in _by_file(group):
            try:
                listed = [c for c in rows if c.get("keys")]
                if listed:
                    switches.set_members(file, [(c["keys"], c["name"], c["before"], c["after"]) for c in listed],
                                         self.backups / new_id("bak"))
                for c in rows:
                    if not c.get("keys"):
                        switches.write(file, c["section"], c["name"], c["before"], c["after"],
                                       self.backups / new_id("bak"))
            except (switches.SettingsError, OSError) as e:
                raise ApiError(str(e)) from e
            for c in rows:
                self.store.update("switch_changes", c["id"], {"undone_at": utc_now()})
        return self.store.one("SELECT * FROM switch_changes WHERE id = ?", change_id)  # type: ignore[return-value]

    def for_name(self, section: str, name: str) -> list[dict]:
        return self.store.all("SELECT * FROM switch_changes WHERE section = ? AND name = ? AND source = ? "
                              "ORDER BY at DESC, rowid DESC", section, name, MINE)

    # ------------------------------------------------------------------ history
    def _known(self) -> dict[tuple[str, str, str], object]:
        """The latest value the log knows for each (file, section, name)."""
        known: dict[tuple[str, str, str], object] = {}
        for at, key, value in self.events():
            known[key] = value
        return known

    def observe(self, snapshot: switches.Snapshot) -> int:
        """Log every switch whose value differs from what the log last knew. On the very first look, the
        switches already set are taken as having always been so: nothing says since when."""
        first = not self.store.get_setting("switches.observed")
        known = self._known()
        now_values = {(f, s, k): v for f, s, k, v in snapshot.entries()}
        added = 0
        for key in set(known) | set(now_values):
            before, after = known.get(key), now_values.get(key)
            if before != after:
                file, section, name = key
                self.store.insert("switch_changes", {
                    "id": new_id("sw"), "section": section, "name": name, "file": file, "project": "",
                    "before": before, "after": after, "source": SEEN, "texts": [],
                    "at": ALWAYS if first else utc_now()})
                added += 1
        self.store.set_setting("switches.observed", True)
        return added

    def events(self) -> list[tuple[str, tuple[str, str, str], object]]:
        """(time, (file, section, name), value from then on), oldest first, for skill and plugin switches. An
        undo is an event of its own."""
        out = []
        for c in self.store.all("SELECT * FROM switch_changes WHERE section IN (?, ?) ORDER BY at, rowid",
                                switches.SKILLS, switches.PLUGINS):
            key = (c["file"], c["section"], c["name"])
            out.append((c["at"], key, c["after"]))
            if c["undone_at"]:
                out.append((c["undone_at"], key, c["before"]))
        out.sort(key=lambda e: e[0])
        return out


def _by_file(items: list[dict]) -> list[tuple[Path, list[dict]]]:
    """The items grouped by their file, in the order each file first appears."""
    groups: dict[str, list[dict]] = {}
    for item in items:
        groups.setdefault(str(item["file"]), []).append(item)
    return [(Path(f), g) for f, g in groups.items()]
