"""Check & evaluate stage: run every available checker on one skill version and keep the report."""
from __future__ import annotations

import json
from pathlib import Path

from ..adapters import Context
from ..engine import run_check
from ..models import to_dict
from ..report.html import write_html
from .jobs import Job
from .protocol import ApiError
from .settings import Settings
from .store import Store, new_id, now
from .workspace import Workspace

# Where a skill sits in the workflow after a check, by verdict.
STAGE_FOR_VERDICT = {"PASS": "approved", "REVIEW": "needs_review", "BLOCK": "blocked", "INCOMPLETE": "needs_review"}


class Checks:
    def __init__(self, store: Store, workspace: Workspace, settings: Settings, home: Path) -> None:
        self.store = store
        self.workspace = workspace
        self.settings = settings
        self.reports = home / "reports"

    def run(self, job: Job, version_id: str, overrides: dict | None = None) -> dict:
        """Runs in a job thread. Returns the finished check row."""
        version = self.workspace.version(version_id)
        opts = self.settings.check_options(overrides or {})
        check_id = new_id("chk")
        out = self.reports / check_id
        out.mkdir(parents=True, exist_ok=True)
        self.store.insert("checks", {"id": check_id, "version_id": version_id, "status": "running",
                                     "report_dir": str(out), "options": opts, "started_at": now()})
        self.store.update("skills", version["skill_id"], {"stage": "checking", "updated_at": now()})
        job.emit("check.created", {"check": check_id, "version": version_id, "skill_id": version["skill_id"]})

        ctx = Context(out_dir=out, llm=opts["llm"], live=opts["live"], upload=opts["upload"],
                      timeout=opts["timeout"], only=set(opts["only"]), skip=set(opts["skip"]))
        ctx.cancel = job.cancel
        path = str(self.workspace.version_dir(version))
        try:
            report = run_check([path], ctx, mode="single", workers=opts["workers"],
                               emit=lambda e, d: job.emit(e, {"check": check_id, **d}))
        except Exception:
            self.store.update("checks", check_id, {"status": "error", "finished_at": now()})
            self.store.update("skills", version["skill_id"], {"stage": "imported", "updated_at": now()})
            raise
        data = to_dict(report)
        (out / "report.json").write_text(json.dumps(data, indent=1, default=str), encoding="utf-8")
        write_html(json.loads(json.dumps(data, default=str)), out / "report.html")
        result = report.results[0]
        status = "cancelled" if job.cancelled() else "done"
        row = self.store.update("checks", check_id, {"status": status, "verdict": result.verdict,
                                                     "scores": result.scores, "reasons": result.verdict_reasons,
                                                     "finished_at": now()})
        stage = STAGE_FOR_VERDICT.get(result.verdict, "needs_review") if status == "done" else "imported"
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
        return self.store.one("SELECT * FROM checks WHERE version_id = ? AND status = 'done' "
                              "ORDER BY started_at DESC LIMIT 1", version_id)
