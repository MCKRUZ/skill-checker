"""Every change to a skill or plugin switch: the ones skillcheck made, which can be undone, and the ones it saw
made elsewhere (Claude Code's /skills menu, a hand edit, a pulled commit). Usage history reads them in time
order, so a run is matched against the switches in force when it ran.

The settings files stay the truth for what is on now; this log only says since when.
"""
from __future__ import annotations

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
               texts: list[str]) -> dict:
        return self.store.insert("switch_changes", {
            "id": new_id("sw"), "section": section, "name": name, "file": str(file),
            "project": str(project or ""), "before": before, "after": after, "source": MINE, "texts": texts,
            "at": utc_now()})

    def write(self, section: str, name: str, file: Path, project: Path | None, value, expect,
              texts: list[str]) -> dict:
        try:
            switches.write(file, section, name, value, expect, self.backups / new_id("bak"))
        except (switches.SettingsError, OSError) as e:
            raise ApiError(str(e)) from e
        return self.record(section, name, file, project, expect, value, texts)

    def undo(self, change_id: str) -> dict:
        change = self.store.one("SELECT * FROM switch_changes WHERE id = ?", change_id)
        if not change or change["source"] != MINE or change["undone_at"]:
            raise ApiError("There is no such change to undo.")
        later = self.store.one("SELECT id FROM switch_changes WHERE file = ? AND section = ? AND name = ? "
                               "AND undone_at IS NULL AND at >= ? AND id != ? AND source = ? LIMIT 1",
                               change["file"], change["section"], change["name"], change["at"], change_id, MINE)
        if later:
            raise ApiError("Undo the later change to the same switch first.")
        try:
            switches.write(Path(change["file"]), change["section"], change["name"], change["before"],
                           change["after"], self.backups / new_id("bak"))
        except (switches.SettingsError, OSError) as e:
            raise ApiError(str(e)) from e
        return self.store.update("switch_changes", change_id, {"undone_at": utc_now()})  # type: ignore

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
        """(time, (file, section, name), value from then on), oldest first. An undo is an event of its own."""
        out = []
        for c in self.store.all("SELECT * FROM switch_changes ORDER BY at, rowid"):
            key = (c["file"], c["section"], c["name"])
            out.append((c["at"], key, c["after"]))
            if c["undone_at"]:
                out.append((c["undone_at"], key, c["before"]))
        out.sort(key=lambda e: e[0])
        return out
