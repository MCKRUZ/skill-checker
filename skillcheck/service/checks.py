"""Check & evaluate stage: run every available checker on one skill version and keep the report."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Callable

from ..adapters import Context
from ..adapters.live import TriggerTest
from ..ai_keys import anthropic_key, openrouter_key
from ..engine import run_check
from ..models import Finding, SkillResult, skill_result, to_dict
from ..recipes import recipe_adapters
from ..report.html import write_html
from ..scoring import score
from .jobs import Job
from .looks import Looks
from .marks import Marks
from .protocol import ApiError
from .second_look import counting
from .settings import Settings
from .store import Store, new_id, now
from .workspace import Workspace, digest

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


def _save_report(out: Path, data: dict) -> None:
    text = json.dumps(data, indent=1, default=str)
    fresh = out / "report.json.new"
    fresh.write_text(text, encoding="utf-8")
    os.replace(fresh, out / "report.json")       # a report being read is never half written
    write_html(json.loads(text), out / "report.html")


class Checks:
    def __init__(self, store: Store, workspace: Workspace, settings: Settings, home: Path,
                 looks: Looks, known_tools: Callable[[], Any] = lambda: None) -> None:
        self.known_tools = known_tools      # what tools this computer has, for the tool-name check
        self.store = store
        self.workspace = workspace
        self.settings = settings
        self.reports = home / "reports"
        self.recipes_dir = home / "recipes"
        self.marks = Marks(store)
        self.looks = looks
        self._marking = threading.Lock()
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
        skill = self.workspace.skill(version["skill_id"])
        before = skill["stage"]
        if not partial:
            self.store.update("skills", version["skill_id"], {"stage": "checking", "updated_at": now()})
        job.emit("check.created", {"check": check_id, "version": version_id, "skill_id": version["skill_id"]})

        ctx = Context(out_dir=out, llm=opts["llm"], live=opts["live"], upload=opts["upload"],
                      llm_model=opts["llm_model"], anthropic_key=anthropic_key() if opts["llm"] or opts["live"] else "",
                      openrouter_key=openrouter_key() if opts["llm"] or opts["live"] else "",
                      timeout=opts["timeout"], only=set(opts["only"]), skip=set(opts["skip"]))
        ctx.cancel = job.cancel
        ctx.extra_adapters = recipe_adapters(self.recipes_dir)
        ctx.known_tools = self.known_tools()
        ctx.origin = skill.get("origin") or {}
        ctx.routing_requests = self.picking_requests(version)
        folder = self.workspace.version_dir(version)
        ctx.before_score = lambda result: self._settle(job, skill, folder, result, opts["llm"], partial)
        try:
            report = run_check([str(folder)], ctx, mode="single", workers=opts["workers"],
                               emit=_tracking_emit(job, check_id))
        except Exception:
            self.store.update("checks", check_id, {"status": "error", "finished_at": now()})
            self.store.update("skills", version["skill_id"], {"stage": before, "updated_at": now()})
            raise
        job.progress.pop("check", None)      # this check is over even if the job (a workflow) goes on
        data = to_dict(report)
        _save_report(out, data)
        result = report.results[0]
        status = "cancelled" if job.cancelled() else "done"
        row = self.store.update("checks", check_id, {"status": status, "verdict": result.verdict,
                                                     "scores": result.scores, "reasons": result.verdict_reasons,
                                                     "finished_at": now()})
        if not partial:
            stage = STAGE_FOR_VERDICT.get(result.verdict, "needs_review") if status == "done" else before
            self.store.update("skills", version["skill_id"], {"stage": stage, "updated_at": now()})
        return row or {}

    def _settle(self, job: Job, skill: dict, folder: Path, result: SkillResult, llm: bool, partial: bool) -> None:
        """Before a verdict: what the owner has marked, then a second look at what still keeps it from passing."""
        self.marks.apply(skill["id"], folder, result)
        score(result)
        if result.verdict in ("REVIEW", "BLOCK") and counting(result) and not partial and not job.cancelled():
            if llm:
                job.step("Taking a second look at the security warnings")
                self.looks.take(skill, folder, result, job.cancel)
            else:
                result.second_look = {"status": "off", "note": "", "asked": 0, "cost_usd": None}
        self.looks.apply(skill, folder, result)

    def picking_requests(self, version: dict) -> list[tuple[str, bool]]:
        """The requests the picking test asked the oldest version this one was made from, or [] to have new ones
        written. New ones on every check would move the score by luck, and an improvement couldn't be told from a
        loss. A version imported again starts afresh: its source may have changed what the skill is for."""
        found: list[tuple[str, bool]] = []
        while True:
            for row in self.store.all("SELECT * FROM checks WHERE version_id = ? AND status = 'done' "
                                      "ORDER BY started_at DESC", version["id"]):
                if requests := _picking_requests(Path(row["report_dir"]) / "report.json"):
                    found = requests
                    break
            if version["created_by"] == "import" or not version["parent_id"]:
                return found
            version = self.workspace.version(version["parent_id"])

    def report(self, check_id: str) -> dict:
        row = self.get(check_id)
        path = Path(row["report_dir"]) / "report.json"
        if not path.is_file():
            raise ApiError("This check has no report yet")
        data = json.loads(path.read_text(encoding="utf-8"))
        return {"check": row, "report": data}

    # ------------------------------------------------------------------ "checked, not a problem"
    def mark(self, check_id: str, refs: list, reason: str | None) -> dict:
        """Mark findings of this check as not a problem, or with no reason, count them again."""
        def decide(skill_id: str, folder: Path, findings: list[Finding]) -> None:
            if reason is None:
                self.marks.remove(skill_id, folder, findings)
            else:
                self.marks.add(skill_id, folder, findings, reason)
        return self._decide(check_id, refs, decide)

    def overrule(self, check_id: str, refs: list, count: bool) -> dict:
        """Count findings the second look cleared, or let it decide about them again."""
        return self._decide(check_id, refs, lambda *where: self.looks.overrule(*where, count))

    def _decide(self, check_id: str, refs: list, decide: Callable[[str, Path, list[Finding]], None]) -> dict:
        """Record what the owner decided about findings of this check. Saved reports of the skill are scored again at
        once, without running any checker. Returns this check's report."""
        with self._marking:
            row = self.get(check_id)
            version = self.workspace.version(row["version_id"])
            folder = self.workspace.version_dir(version)
            if not folder.is_dir() or digest(folder) != version["digest"]:
                raise ApiError("This version's files changed after it was checked. Check it again first.")
            findings = _pick(skill_result(self.report(check_id)["report"]["results"][0]), refs)
            decide(version["skill_id"], folder, findings)
            self._score_again(version["skill_id"])
            return self.report(check_id)

    def score_again(self, skill_id: str) -> None:
        """Something outside the reports changed what may be cleared, such as who made the skill."""
        with self._marking:
            self._score_again(skill_id)

    def _score_again(self, skill_id: str) -> None:
        skill = self.workspace.skill(skill_id)
        for row in self.store.all("SELECT c.*, v.path FROM checks c JOIN versions v ON v.id = c.version_id "
                                  "WHERE v.skill_id = ? AND c.status = 'done'", skill_id):
            out, folder = Path(row["report_dir"]), Path(row["path"])
            if not folder.is_dir() or not (out / "report.json").is_file():
                continue
            data = json.loads((out / "report.json").read_text(encoding="utf-8"))
            result = skill_result(data["results"][0])
            marked = self.marks.apply(skill_id, folder, result)
            if not self.looks.apply(skill, folder, result) and not marked:
                continue
            score(result)
            _save_report(out, {**data, "results": [to_dict(result)]})
            self.store.update("checks", row["id"], {"verdict": result.verdict, "scores": result.scores,
                                                    "reasons": result.verdict_reasons})
        latest = self.store.one("SELECT c.verdict FROM checks c JOIN versions v ON v.id = c.version_id "
                                f"WHERE v.skill_id = ? AND c.status = 'done' AND {FULL_CHECK} "
                                "ORDER BY c.started_at DESC, c.rowid DESC LIMIT 1", skill_id)
        if latest and self.workspace.skill(skill_id)["stage"] in STAGE_FOR_VERDICT.values():
            self.store.update("skills", skill_id, {"stage": STAGE_FOR_VERDICT.get(latest["verdict"], "needs_review"),
                                                   "updated_at": now()})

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


def _picking_requests(report: Path) -> list[tuple[str, bool]]:
    """The requests a saved report's picking test asked, each with whether the skill should have been picked."""
    if not report.is_file():
        return []
    results = json.loads(report.read_text(encoding="utf-8")).get("results") or [{}]
    return [(s["prompt"], s["should_trigger"]) for run in results[0].get("runs", [])
            if run.get("tool") == TriggerTest.id and run.get("status") == "ok"
            for s in run.get("metrics", {}).get("samples", [])]


def _pick(result: SkillResult, refs: list) -> list[Finding]:
    """The findings the app points at, by checker and place in its list. Their text comes from our own report."""
    runs = {run.tool: run for run in result.runs}
    picked = []
    for ref in refs:
        run = runs.get(ref.get("tool")) if isinstance(ref, dict) and isinstance(ref.get("tool"), str) else None
        index = ref.get("index") if run else None
        if not run or type(index) is not int or not 0 <= index < len(run.findings):
            raise ApiError("That finding isn't in this report")
        if run.findings[index].severity == "info":
            raise ApiError("That note doesn't count toward the verdict, so there's nothing to mark")
        picked.append(run.findings[index])
    if not picked:
        raise ApiError("Choose at least one finding")
    return picked
