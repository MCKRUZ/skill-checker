"""Check & evaluate stage: run every available checker on one skill version and keep the report."""
from __future__ import annotations

import json
import threading
from pathlib import Path

from ..adapters import Context
from ..ai_keys import anthropic_key, openrouter_key
from ..engine import run_check
from ..models import to_dict
from ..recipes import recipe_adapters
from ..report.html import write_html
from .jobs import Job
from .protocol import ApiError
from .settings import Settings
from .store import Store, new_id, now
from .workspace import Workspace

# Where a skill sits in the workflow after a check, by verdict.
# A check run with `only` (trying one checker) is partial: it keeps its report but never decides a skill's verdict.
FULL_CHECK = "COALESCE(json_array_length(json_extract(options_json, '$.only')), 0) = 0"

# Checks that run at once; the others wait their turn. Each runs up to `workers` checkers side by side, so a
# "check every waiting skill" on a large board starts at most this many times that, not one per skill.
MAX_PARALLEL_CHECKS = 2

STAGE_FOR_VERDICT = {"PASS": "approved", "REVIEW": "needs_review", "BLOCK": "blocked", "INCOMPLETE": "needs_review"}


def _tracking_emit(job: Job, check_id: str):
    """Forwards check events and keeps a snapshot of progress on the job, so a UI that opens (or reloads)
    mid-check can show where it is from `jobs.list`."""
    state: dict = {"check": check_id, "total": 0, "done": 0, "tools": {}}

    def emit(event: str, d: dict) -> None:
        if event == "check.started":
            state["total"] = d["total"]
        elif event == "check.tool_started":
            state["tools"][d["tool"]] = {"tool": d["tool"], "display": d["display"], "status": "running",
                                         "findings": 0, "reason": "", "duration": 0}
        elif event == "check.tool_done":
            state["done"] = d["done"]
            state["tools"][d["tool"]] = {"tool": d["tool"], "display": d["display"], "status": d["status"],
                                         "findings": d["findings"], "reason": d["reason"],
                                         "duration": d["duration_s"]}
        job.progress = {**job.progress, "check": {**state, "tools": list(state["tools"].values())}}
        job.emit(event, {"check": check_id, **d})

    return emit


class Checks:
    def __init__(self, store: Store, workspace: Workspace, settings: Settings, home: Path) -> None:
        self.store = store
        self.workspace = workspace
        self.settings = settings
        self.reports = home / "reports"
        self.recipes_dir = home / "recipes"
        self._slots = threading.BoundedSemaphore(MAX_PARALLEL_CHECKS)

    def run(self, job: Job, version_id: str, overrides: dict | None = None) -> dict:
        """Runs in a job thread, once a slot is free. Returns the finished check row."""
        self._take_slot(job)
        try:
            return self._run(job, version_id, overrides)
        finally:
            self._slots.release()

    def _take_slot(self, job: Job) -> None:
        if self._slots.acquire(blocking=False):
            return
        job.step("Waiting for another check to finish")
        while not self._slots.acquire(timeout=0.25):
            if job.cancelled():
                raise ApiError("Cancelled before it started")
        job.step("Checking")

    def _run(self, job: Job, version_id: str, overrides: dict | None) -> dict:
        version = self.workspace.version(version_id)
        opts = self.settings.check_options(overrides or {})
        check_id = new_id("chk")
        out = self.reports / check_id
        out.mkdir(parents=True, exist_ok=True)
        self.store.insert("checks", {"id": check_id, "version_id": version_id, "status": "running",
                                     "report_dir": str(out), "options": opts, "started_at": now()})
        partial = bool(opts["only"])
        before = self.workspace.skill(version["skill_id"])["stage"]
        if not partial:
            self.store.update("skills", version["skill_id"], {"stage": "checking", "updated_at": now()})
        job.emit("check.created", {"check": check_id, "version": version_id, "skill_id": version["skill_id"]})

        ctx = Context(out_dir=out, llm=opts["llm"], live=opts["live"], upload=opts["upload"],
                      anthropic_key=anthropic_key() if opts["llm"] or opts["live"] else "",
                      openrouter_key=openrouter_key() if opts["llm"] or opts["live"] else "",
                      timeout=opts["timeout"], only=set(opts["only"]), skip=set(opts["skip"]))
        ctx.cancel = job.cancel
        ctx.extra_adapters = recipe_adapters(self.recipes_dir)
        path = str(self.workspace.version_dir(version))
        try:
            report = run_check([path], ctx, mode="single", workers=opts["workers"],
                               emit=_tracking_emit(job, check_id))
        except Exception:
            self.store.update("checks", check_id, {"status": "error", "finished_at": now()})
            self.store.update("skills", version["skill_id"], {"stage": before, "updated_at": now()})
            raise
        job.progress.pop("check", None)      # this check is over even if the job (a workflow) goes on
        data = to_dict(report)
        (out / "report.json").write_text(json.dumps(data, indent=1, default=str), encoding="utf-8")
        write_html(json.loads(json.dumps(data, default=str)), out / "report.html")
        result = report.results[0]
        status = "cancelled" if job.cancelled() else "done"
        row = self.store.update("checks", check_id, {"status": status, "verdict": result.verdict,
                                                     "scores": result.scores, "reasons": result.verdict_reasons,
                                                     "finished_at": now()})
        if not partial:
            stage = STAGE_FOR_VERDICT.get(result.verdict, "needs_review") if status == "done" else before
            self.store.update("skills", version["skill_id"], {"stage": stage, "updated_at": now()})
        return row or {}

    def report(self, check_id: str) -> dict:
        row = self.get(check_id)
        path = Path(row["report_dir"]) / "report.json"
        if not path.is_file():
            raise ApiError("This check has no report yet")
        data = json.loads(path.read_text(encoding="utf-8"))
        return {"check": row, "report": data}

    def get(self, check_id: str) -> dict:
        row = self.store.one("SELECT * FROM checks WHERE id = ?", check_id)
        if not row:
            raise ApiError(f"No such check: {check_id}")
        return row

    def for_version(self, version_id: str) -> list[dict]:
        return self.store.all("SELECT * FROM checks WHERE version_id = ? ORDER BY started_at DESC", version_id)

    def latest_for_version(self, version_id: str) -> dict | None:
        """The finished full check that decides this version's verdict (partial checks never do)."""
        return self.store.one(f"SELECT * FROM checks WHERE version_id = ? AND status = 'done' AND {FULL_CHECK} "
                              "ORDER BY started_at DESC LIMIT 1", version_id)
