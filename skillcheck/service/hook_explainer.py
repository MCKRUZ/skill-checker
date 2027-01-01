"""Explain with Claude, run automatically (setting `hook_explain_auto`): every hook once, then only one whose text,
script or findings changed. An answer is kept per exact text sent, so an unchanged hook is never asked again.

A run asks about hooks with findings first, then the owner's own, then a project's, then a plugin's. It stops before an
answer could take the day's spend past `hook_explain_limit_usd`: each ask may cost up to its own limit, so that is what
is counted before it. An answer that was cut off is paid for and remembered, and isn't asked again on its own until
the hook's text changes. Only a script inside the hook's own folder (home, project or plugin) is sent on its own: a
project's settings could name any file on the PC. It starts on its own (maybe_start) only:
  * when the setting is on;
  * once the session logs are read whole: before that a tool used this week can look gone, the findings differ, and
    every answer would be bought twice;
  * never offline (SKILLCHECK_OFFLINE=1), which is how tests run.
  * while one more ask still fits under today's cap: otherwise each look would start a run that stops at once.
Pressing the button on the page (start) skips the first two, never the limit.
"""
from __future__ import annotations

import os
import threading
from collections.abc import Callable
from pathlib import Path

from .hook_detail import BUDGET_USD, HookDetail
from .protocol import ApiError
from .session_grades import estimate_usd

KIND = "hook-explain-auto"
YOURS_FIRST = {"user": 0, "local": 1, "project": 1, "managed": 1}     # anything else is a plugin's: 2


class HookExplainer:
    def __init__(self, detail: HookDetail, settings, jobs, facts,
                 wait_for_pages: Callable[[], None] = lambda: None) -> None:
        self.detail = detail
        self.settings = settings
        self.jobs = jobs
        self.facts = facts
        self.wait_for_pages = wait_for_pages
        self._look_waits = threading.Lock()     # held from a look being asked for until it begins

    def status(self) -> dict:
        running, today = self._running(), self.detail.spent_today()
        return {"enabled": bool(self.settings.get("hook_explain_auto")),
                "limit_usd": float(self.settings.get("hook_explain_limit_usd")),
                "spent_today_usd": round(today, 4), "room_today": self._room(today),
                "waiting": len(self.waiting()), "job": running}

    def _room(self, today: float) -> bool:
        """True while one more ask, at its own limit, still fits under today's cap."""
        return today + BUDGET_USD <= float(self.settings.get("hook_explain_limit_usd"))

    def maybe_start(self) -> dict | None:
        if os.environ.get("SKILLCHECK_OFFLINE") == "1" or not self.settings.get("hook_explain_auto"):
            return None
        if not self.facts.caught_up() or self._running() or not self._room(self.detail.spent_today()):
            return None
        if not self.waiting():
            return None
        return self.start()

    def maybe_start_soon(self) -> None:
        """maybe_start, off the caller's thread: finding what waits reads every hook's script. It waits
        for the pages being answered, and one look serves all that were asked for meanwhile."""
        if not self._look_waits.acquire(blocking=False):
            return                  # one is about to begin, and will see what this one would

        def look() -> None:
            try:
                self.wait_for_pages()
            finally:
                self._look_waits.release()
            try:
                self.maybe_start()
            except ApiError:
                pass                # another look started the run first
        threading.Thread(target=look, name="hook-explain-look", daemon=True).start()

    def start(self) -> dict:
        running = self._running()
        if running:
            return running
        return self.jobs.start(KIND, "Explain hooks with Claude", "hooks", self.run, claims=[KIND]).view()

    def stop(self) -> dict:
        running = self._running()
        return self.jobs.cancel(running["id"]) if running else {"stopped": False}

    def waiting(self) -> list[tuple[str, str]]:
        """(hook id, what Claude would be sent) for each hook with no answer to its current text, in asking order."""
        known, model = self.detail.known(), self.settings.model("explain_hooks_auto")
        rows = []
        for src in self.detail.hooks.entries():
            if not self._own(src):
                continue
            found = self.detail.found(src, known)
            payload, why_not = self.detail.payload(src, known)
            if why_not or self.detail.kept(payload, model) or self.detail.failed(payload, model):
                continue
            order = (0 if found else 1, YOURS_FIRST.get(src["row"]["scope"], 2), src["row"]["id"])
            rows.append((order, src["row"]["id"], payload))
        return [(hook_id, payload) for _, hook_id, payload in sorted(rows)]

    def run(self, job) -> dict:
        limit, model = float(self.settings.get("hook_explain_limit_usd")), self.settings.model("explain_hooks_auto")
        todo = self.waiting()
        today = self.detail.spent_today()
        spent, explained, failed, full = 0.0, 0, 0, False
        for n, (_, payload) in enumerate(todo, 1):
            if job.cancelled():
                break
            guess = estimate_usd(payload)
            if today + spent + BUDGET_USD > limit:
                full = True
                break
            job.step(f"Explaining hook {n} of {len(todo)}", spent_usd=round(spent, 4), done=n - 1, total=len(todo))
            try:
                kept = self.detail.ask_about(payload, model, job.cancel)
            except ApiError as e:
                failed += 1
                cut = self.detail.failed(payload, model)
                if cut is None:         # Claude couldn't be reached: the next hook wouldn't fare better
                    break
                spent += cut["cost_usd"] or guess
                continue
            spent += kept["cost_usd"] if kept["cost_usd"] is not None else guess
            explained += 1
        return {"explained": explained, "failed": failed, "spent_usd": round(spent, 4), "stopped_at_limit": full,
                "waiting": len(todo) - explained}

    def _own(self, src: dict) -> bool:
        script = src["scripts"][0] if src["scripts"] else None
        if script is None:
            return True
        row = src["row"]
        base = src["plugin_root"] or (Path(row["project"]) if row["project"] else self.detail.hooks.home)
        try:
            return script.resolve().is_relative_to(Path(base).resolve())
        except OSError:
            return False

    def _running(self) -> dict | None:
        return next((j for j in self.jobs.list() if j["kind"] == KIND and j["status"] == "running"), None)
