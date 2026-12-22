"""The hooks review board: each hook in one group, with the plain reasons it is there.
  * look (worth a look): something found on this PC, Claude's verdict says review or probably not needed, its moment
    never came in 30 days (judged only once the logs are read whole), or it is slow at a moment that comes every step;
  * unreviewed: nothing found, and its owner hasn't marked it;
  * kept: its owner looked and marked it Kept. A mark holds only while the hook's settings entry and its script are
    unchanged, the way a kept explanation does: a changed hook is a different hook to judge;
  * off: set aside by skillcheck, or its plugin is off.
A Kept mark wins over what was found: the owner has seen it. Only the owner makes one, from the page.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from . import hook_moments
from .hook_detail import HookDetail
from .protocol import ApiError
from .setup_checks import EVERY_TURN, HOOK_MS
from .store import Store, now

DAYS = 30
# Never a reason to look on its own: true of a whole kind of hook, or (an empty folder) as often a queue that was
# just emptied as a folder of lessons never written. Claude is still told, and its verdict can make it one.
QUIET = {"every_tool", "empty_folder"}
SLIPS = {"matcher_rule", "unset_variable", "ms_timeout"}   # hook_slips: each has a fix


class HookReview:
    def __init__(self, store: Store, detail: HookDetail, facts) -> None:
        self.store = store
        self.detail = detail
        self.hooks = detail.hooks
        self.facts = facts

    def board(self) -> dict:
        known, read = self.detail.known(), self.facts.caught_up()
        timed = {(h["event"], h["command"]): h for h in self.facts.hooks(DAYS)}
        marks = {r["hook_id"]: r for r in self.store.all("SELECT * FROM hook_reviews")}
        cards = [self._card(src, known, read, timed, marks) for src in self.hooks.entries(states=True)]
        cards += [{**a, "id": a["id"], "group": "off", "reasons": ["Set aside by skillcheck."], "aside_id": a["id"],
                   "purpose": "", "scope": "", "verdict": "", "verdict_line": "", "kept_reason": "",
                   "can_turn_off": False} for a in self.hooks.list()["aside"]]
        return {"hooks": cards, "logs_read": read}

    def keep(self, hook_id: str, reason: str = "") -> dict:
        src = self.hooks.source(hook_id)
        with self.store.transaction() as db:
            db.execute("INSERT INTO hook_reviews (hook_id, version, script_hash, reason, at) VALUES (?, ?, ?, ?, ?) "
                       "ON CONFLICT(hook_id) DO UPDATE SET version = excluded.version, "
                       "script_hash = excluded.script_hash, reason = excluded.reason, at = excluded.at",
                       (hook_id, src["row"]["version"], _script_hash(src), reason.strip()[:500], now()))
        return {"kept": hook_id}

    def unkeep(self, hook_id: str) -> dict:
        if not isinstance(hook_id, str) or not hook_id:
            raise ApiError("That isn't a hook skillcheck listed.")
        with self.store.transaction() as db:
            db.execute("DELETE FROM hook_reviews WHERE hook_id = ?", (hook_id,))
        return {"kept": None}

    def _card(self, src: dict, known, read: bool, timed: dict, marks: dict) -> dict:
        row = src["row"]
        found = self.detail.found(src, known)
        payload, why_not = self.detail.payload(src, known)
        answer = self.detail.kept(payload) if not why_not else None
        verdict = (answer or {}).get("verdict", "")
        reasons = [f["text"] for f in found if f["code"] not in QUIET]
        if verdict in ("review", "not_needed"):
            reasons.append(_verdict_line(answer["text"]))
        reasons += self._usage(row, read, timed)
        mark = marks.get(row["id"])
        kept = bool(mark) and mark["version"] == row["version"] and mark["script_hash"] == _script_hash(src)
        if row.get("plugin_on") is False:
            group = "off"
        elif kept:
            group = "kept"
        else:
            group = "look" if reasons else "unreviewed"
        return {"id": row["id"], "event": row["event"], "matcher": row["matcher"], "type": row["type"],
                "command": row["command"], "detail": row["detail"], "purpose": row["purpose"],
                "script": row["script"], "scope": row["scope"], "project_name": row["project_name"],
                "plugin": row["plugin"], "file": row["file"], "group": group, "index": row["index"],
                "version": row["version"], "reasons": reasons, "verdict": verdict,
                "verdict_line": _verdict_line(answer["text"]) if answer else "",
                "kept_reason": mark["reason"] if kept else "", "can_turn_off": row["can_turn_off"],
                "aside_id": "", "group_index": row["group"],
                "fix": verdict in ("review", "not_needed") or any(f["code"] in SLIPS for f in found)}

    def _usage(self, row: dict, read: bool, timed: dict) -> list[str]:
        out = []
        moment = hook_moments.moment(self.store, row["event"], row["matcher"],
                                     Path(row["project"]) if row["project"] else None, DAYS)
        if read and moment["happened"] == 0:
            out.append(f"Its moment didn't come once in the last {DAYS} days, so it never ran.")
        t = timed.get((row["event"], row["command"]))
        if t and t["timed"] and row["event"] in EVERY_TURN:
            average = t["total_ms"] / t["timed"]
            if average >= HOOK_MS[0]:
                out.append(f"It takes about {average / 1000:.1f} s each time it runs, and it ran {t['runs']} times "
                           f"in the last {DAYS} days.")
        return out


def _script_hash(src: dict) -> str:
    if not src["scripts"]:
        return ""
    try:
        return hashlib.sha256(src["scripts"][0].read_bytes()).hexdigest()
    except OSError:
        return ""


def _verdict_line(text: str) -> str:
    return next((line.strip() for line in text.splitlines() if line.strip().lower().startswith("verdict")), "")
