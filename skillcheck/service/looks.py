"""The second look's answers: asked for once per version, kept, and put on each finding of a report.

An answer is kept for exactly the skill it was given about: any change to the skill asks again. A "false alarm" clears
its warning only when all of these hold; otherwise it is shown as a suggestion for the owner to accept:
* the setting `second_look_auto` is on;
* skillcheck has proof that the owner made the skill (Provenance.surely_made), because a downloaded skill is the one
  with a reason to fool it;
* nothing in second_look.held stands against it;
* the owner hasn't said to count that warning anyway. That outlives edits: it can only make a verdict stricter."""
from __future__ import annotations

import hashlib
import threading
from pathlib import Path
from typing import Callable

from .. import claude_models
from ..models import Finding, SkillResult
from . import second_look as sl
from .marks import COLUMNS, finding_keys
from .settings import Settings
from .store import Store, new_id, now

MAX_ASKED = 40
Ask = Callable[[str, threading.Event | None, str], sl.Reply]


def asked_with(model: str) -> str:
    """Better rules or another model deserve a new answer, so they are part of what an answer is kept under."""
    return hashlib.sha256(f"{model}\0{sl.RULES}".encode()).hexdigest()[:12]


def _same_warning(row: dict) -> tuple:
    return row["tool"], row["rule"], row["title"], row["file"]


class Looks:
    def __init__(self, store: Store, settings: Settings, surely_made: Callable[[dict], bool],
                 ask: Ask | None = None) -> None:
        self.store = store
        self.settings = settings
        self.surely_made = surely_made
        self.ask = ask or (lambda text, cancel, model: sl.ask_claude(text, cancel, model=model))

    def take(self, skill: dict, folder: Path, result: SkillResult, cancel: threading.Event) -> None:
        """Ask about every security warning that counts and has no answer yet. Nothing that goes wrong here may cost
        the check: the warnings then simply stand."""
        found = sl.counting(result)
        if not found:
            return
        try:
            result.second_look = self._take(skill, folder, found, result.skill.name, cancel)
        except sl.LookError as e:
            result.second_look = {"status": "failed", "note": str(e), "asked": 0, "cost_usd": None}
        except Exception as e:  # noqa: BLE001 - as for a broken checker, the report must still be made
            result.second_look = {"status": "failed", "note": f"{type(e).__name__}: {e}", "asked": 0, "cost_usd": None}

    def _take(self, skill: dict, folder: Path, found: list[Finding], name: str, cancel: threading.Event) -> dict:
        files, rows, model = sl.read_files(folder), self._rows(skill["id"]), self._model()
        todo = {key: f for key, f in zip(self._keys(folder, found, model), found, strict=True)
                if key not in rows and not sl.unshowable(f, files)}
        keys, asked = list(todo)[:MAX_ASKED], list(todo.values())[:MAX_ASKED]
        if not asked:
            return {"status": "done", "note": "", "asked": 0, "cost_usd": 0.0}
        reply = self.ask(sl.prompt(name, asked, files), cancel, model)
        try:
            if reply.stopped:
                raise sl.LookError("Claude's safety filter stopped its answer")
            answers = sl.read_answers(reply.text, asked, files)
        except sl.LookError as e:   # the question was still asked and paid for
            return {"status": "failed", "note": f"{e}, so every warning still counts.", "asked": len(asked),
                    "cost_usd": reply.cost_usd, "stopped": reply.stopped}
        for key, answer in zip(keys, answers, strict=True):
            if answer:
                self.store.insert("finding_looks", {
                    "id": new_id("lok"), "skill_id": skill["id"], **dict(zip(COLUMNS, key, strict=True)),
                    "answer": answer["answer"], "why": answer["why"], "quote": answer["quote"],
                    "quote_line": answer["line"], "at": now()})
        missing = len(todo) - sum(a is not None for a in answers)
        note = f"{missing} of {len(todo)} warnings got no usable answer, so they still count." if missing else ""
        return {"status": "done", "note": note, "asked": len(asked), "cost_usd": reply.cost_usd}

    def apply(self, skill: dict, folder: Path, result: SkillResult) -> bool:
        """Put each answer on its finding and decide whether it clears it. True if any finding changed."""
        rows = self._rows(skill["id"])
        findings = [f for run in result.runs for f in run.findings]
        if not rows and not any(f.look for f in findings):
            return False
        files = sl.read_files(folder)
        counted = {_same_warning(r) for r in rows.values() if r["overruled"]}
        allowed = self._not_allowed(skill)
        changed = False
        for f, key in zip(findings, self._keys(folder, findings, self._model()), strict=True):
            look = self._look(rows[key], f, result, files, counted, allowed) if key in rows else {}
            changed = changed or f.look != look
            f.look = look
        return changed

    @staticmethod
    def _look(row: dict, f: Finding, result: SkillResult, files: sl.Files, counted: set[tuple],
              not_allowed: tuple[str, str]) -> dict:
        look = {"answer": row["answer"], "why": row["why"], "quote": row["quote"], "line": row["quote_line"],
                "cleared": False, "held_by": "", "held": ""}
        if row["answer"] != sl.FALSE_ALARM:
            return look
        if _same_warning(row) in counted:
            by, why = "you", "You said to count this warning anyway."
        elif reason := sl.held(result, f, files):
            by, why = "guard", reason
        else:
            by, why = not_allowed
        return {**look, "cleared": not by, "held_by": by, "held": why}

    def _not_allowed(self, skill: dict) -> tuple[str, str]:
        if not self.settings.get("second_look_auto"):
            return "off", "Clearing false alarms automatically is off in Settings."
        if not self.surely_made(skill):
            return "owner", "skillcheck has no proof that you made this skill."
        return "", ""

    def overrule(self, skill_id: str, folder: Path, findings: list[Finding], count: bool) -> None:
        """Count these warnings whatever the second look says, or let it decide again."""
        rows = self._rows(skill_id)
        picked = {_same_warning(rows[key]) for key in self._keys(folder, findings, self._model()) if key in rows}
        for row in self._all(skill_id):
            if _same_warning(row) in picked:
                self.store.update("finding_looks", row["id"], {"overruled": int(count)})

    def _model(self) -> str:
        return claude_models.model_for(self.settings, "second_look")

    @staticmethod
    def _keys(folder: Path, findings: list[Finding], model: str) -> list[tuple]:
        asked = asked_with(model)
        return [(*key[:-1], f"{key[-1]}:{asked}") for key in finding_keys(folder, findings)]

    def _all(self, skill_id: str) -> list[dict]:
        return self.store.all("SELECT * FROM finding_looks WHERE skill_id = ? ORDER BY at, rowid", skill_id)

    def _rows(self, skill_id: str) -> dict[tuple, dict]:
        return {tuple(r[c] for c in COLUMNS): r for r in self._all(skill_id)}
