"""Review with Claude: the owner's instruction files, piece by piece, to the standard of a careful hand review.

One click starts one job with a single spending cap (`review_limit_usd`): free checks; the evidence pack
(review_pack); research on current guidance, kept for RESEARCH_DAYS; the review by one model; and a check of it by
another. A step starts only when what is left of the cap covers its estimate. Nothing is changed until the owner
decides piece by piece and applies; each file change can then be undone (FileChanges), all of a review's together.
A decision holds only while its piece's text is unchanged: a file edited since the review must be reviewed again."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from .. import claude_models as cm
from . import memory as mem
from . import review_briefs as briefs
from . import review_files as extra
from . import review_pack as pack
from .jobs import Job, Jobs
from .protocol import ApiError
from .review_apply import CHOICES, new_texts
from .review_pieces import ReviewFile, free_checks
from .review_runs import READ_TOOLS, WEB_TOOLS, RunError, read_check, read_review, read_talk, run_claude
from .store import Store, new_id, now

RESEARCH_DAYS = 30
USER = "user"
# Rough sizes for estimates, from tokens the reviewer reads and writes; Claude Code's tool turns re-read context.
TURN_FACTOR = 3
OUT_PER_PIECE = {"review": 450, "check": 150}
RESEARCH_IN_CHARS, RESEARCH_OUT = 240_000, 6000


class InstructionReview:
    def __init__(self, store: Store, settings, jobs: Jobs, memory: mem.Memory, insights, app_home: Path,
                 run=run_claude) -> None:
        self.store, self.settings, self.jobs, self.memory, self.insights = store, settings, jobs, memory, insights
        self.root = app_home / "reviews"
        self.run = run

    def handlers(self) -> dict:
        return {
            "review.scopes": lambda p: self.scopes(),
            "review.estimate": lambda p: self.estimate(_scope(p), p.get("model"), p.get("check_model")),
            "review.start": lambda p: self.start(_scope(p), p.get("model"), p.get("check_model")),
            "review.latest": lambda p: self.latest(_scope(p)),
            "review.get": lambda p: self.get(_need(p, "id")),
            "review.decide": lambda p: self.decide(_need(p, "id"), _need(p, "item"), _need(p, "choice"),
                                                   p.get("note") or ""),
            "review.talk": lambda p: self.talk(_need(p, "id"), _need(p, "item"), _need(p, "note"), p.get("model")),
            "review.preview": lambda p: self.preview(_need(p, "id")),
            "review.apply": lambda p: self.apply(_need(p, "id")),
            "review.undo": lambda p: self.undo(_need(p, "id")),
        }

    # ------------------------------------------------------------------ what is reviewed
    def scopes(self) -> dict:
        rows = self.memory._found()
        projects = sorted({(r["project"], r["project_name"]) for r in rows
                           if r["project"] and r["kind"] in (mem.MEMORY, mem.RULE)}, key=lambda t: t[1].casefold())
        return {"scopes": [{"id": USER, "label": "Your own files (every project)"}]
                + [{"id": p, "label": name} for p, name in projects]}

    def _files(self, scope: str) -> list[ReviewFile]:
        rows = [r for r in self.memory._found() if r["kind"] in (mem.MEMORY, mem.RULE) and not r["off"]]
        claude = self.memory.home / ".claude"
        mine = [r for r in rows if r["scope"] == mem.USER]
        if scope == USER:
            chosen, context = mine, []
        else:
            chosen = [r for r in rows if r["project"] == scope and r["scope"] in (mem.PROJECT, mem.LOCAL)]
            context = mine
        if not chosen:
            raise ApiError("There are no instruction files there to review.")

        def name(r: dict, prefix: str = "") -> str:
            base = Path(r["project"]) if r["project"] else claude
            return prefix + Path(r["file"]).relative_to(base).as_posix()

        def loads(r: dict) -> str:
            return "with matching files" if r["kind"] == mem.RULE and r["paths"] else "every session"

        def file(r: dict, under_review: bool, prefix: str = "") -> ReviewFile:
            return ReviewFile(name(r, prefix), r["file"], mem._text(Path(r["file"])), loads(r), under_review, r["kind"])
        out = [file(r, True) for r in chosen] + [file(r, False, "yours/") for r in context]
        return out + extra.files(self.memory.home, Path(scope) if scope != USER else None,
                                 {mem._key(f.path) for f in out})

    # ------------------------------------------------------------------ cost
    def _research(self) -> dict | None:
        row = self.store.one("SELECT * FROM review_research ORDER BY at DESC LIMIT 1")
        if row and datetime.fromisoformat(row["at"]) > datetime.now().astimezone() - timedelta(days=RESEARCH_DAYS):
            return row
        return None

    def _models(self, model: object, check_model: object) -> tuple[str, str]:
        try:
            first = cm.model_for(self.settings, "review", model)
            second = cm.model_for(self.settings, "review_check", check_model)
        except cm.ModelError as e:
            raise ApiError(str(e)) from e
        if first == second:
            raise ApiError("The check must be done by a different model from the review, so it is independent.")
        return first, second

    def estimate(self, scope: str, model: object = None, check_model: object = None) -> dict:
        files = self._files(scope)
        first, second = self._models(model, check_model)
        free = free_checks(files)
        reviewed = sum(1 for p in free["pieces"] if any(f.name == p["file"] and f.under_review for f in files))
        chars = sum(len(f.text) for f in files) + pack.MAX_NOTES_BYTES // 2 + pack.MAX_REPORT_CHARS // 2
        steps = []
        if not self._research():
            steps.append({"step": "research", "model": first,
                          "usd": cm.estimate_usd(first, RESEARCH_IN_CHARS, RESEARCH_OUT)})
        steps.append({"step": "review", "model": first,
                      "usd": cm.estimate_usd(first, chars * TURN_FACTOR, OUT_PER_PIECE["review"] * reviewed)})
        steps.append({"step": "check", "model": second,
                      "usd": cm.estimate_usd(second, chars * TURN_FACTOR, OUT_PER_PIECE["check"] * reviewed)})
        total = sum(s["usd"] or 0 for s in steps)
        return {"scope": scope, "files": len([f for f in files if f.under_review]), "pieces": reviewed,
                "steps": steps, "total_usd": round(total, 2), "limit_usd": self.settings.get("review_limit_usd"),
                "model": first, "check_model": second, "research_kept": bool(self._research())}

    # ------------------------------------------------------------------ the run
    def start(self, scope: str, model: object = None, check_model: object = None) -> dict:
        plan = self.estimate(scope, model, check_model)
        review_id = new_id("rv")
        self.store.insert("instruction_reviews", {"id": review_id, "scope": scope, "status": "running",
                                                  "model": plan["model"], "check_model": plan["check_model"],
                                                  "at": now()})
        try:
            job = self.jobs.start("review", "Review instruction files with Claude", review_id,
                                  lambda job: self._work(job, review_id, scope, plan), claims=[f"review:{scope}"])
        except ApiError:
            self.store.delete("instruction_reviews", review_id)
            raise
        return job.view()

    def _work(self, job: Job, review_id: str, scope: str, plan: dict) -> dict:
        limit, spent = float(self.settings.get("review_limit_usd")), 0.0
        folder = self.root / review_id / "pack"
        try:
            job.step("Reading your files and checking what is free to check")
            files = self._files(scope)
            free = free_checks(files)
            reviewed = {f.name for f in files if f.under_review}
            outcomes = self.insights.outcomes() if hasattr(self.insights, "outcomes") else None
            reports = self.insights.reports()["reports"]
            report = self.insights.report(reports[0]["file"])["html"] if reports else None
            held = pack.build(folder, self.memory.home, files, free, self.memory._found(),
                              "" if scope == USER else scope, report, outcomes)
            spent, research = self._step_research(job, folder, plan, limit, spent)
            if research:
                held.append("research.md")
            job.step(f"{cm.label(plan['model'])} is reviewing {len(reviewed)} files")
            spent = self._room(plan, "review", limit, spent)
            run = self.run(briefs.review(free["pieces"], reviewed, held, bool(research)), folder, READ_TOOLS,
                           plan["model"], limit - spent, job.cancel)
            spent += run.cost_usd
            if run.cut_off:
                raise RunError(f"The review stopped before it finished: {run.why}", 0)
            result = {**read_review(run.text, free["pieces"], reviewed, folder, set(held)), "free": free,
                      "held": held, "checked": False, "check_note": ""}
            spent, result = self._step_check(job, folder, plan, held, result, limit, spent)
            self.store.update("instruction_reviews", review_id, {"status": "done", "cost_usd": spent,
                                                                 "result": result})
            return {"review": review_id, "cost_usd": spent}
        except RunError as e:
            spent += e.cost_usd
            self._ended(job, review_id, str(e), spent)
            raise ApiError(f"{e} (spent about ${spent:.2f})") from e
        except Exception as e:
            self._ended(job, review_id, str(e) if isinstance(e, ApiError) else f"{type(e).__name__}: {e}", spent)
            raise

    def _ended(self, job: Job, review_id: str, error: str, spent: float) -> None:
        status, error = ("cancelled", "") if job.cancelled() else ("error", error)
        self.store.update("instruction_reviews", review_id, {"status": status, "error": error, "cost_usd": spent})

    def _room(self, plan: dict, step: str, limit: float, spent: float) -> float:
        need = next((s["usd"] or 0 for s in plan["steps"] if s["step"] == step), 0)
        if spent + min(need, limit * 0.2) > limit:
            raise RunError(f"The {step} step won't fit in what is left of the ${limit:.2f} cap", 0)
        return spent

    def _step_research(self, job: Job, folder: Path, plan: dict, limit: float, spent: float) -> tuple[float, str]:
        kept = self._research()
        if kept:
            (folder / "research.md").write_text(kept["text"], encoding="utf-8")
            return spent, kept["text"]
        job.step(f"{cm.label(plan['model'])} is researching current guidance on the web")
        spent = self._room(plan, "research", limit, spent)
        scratch = folder.parent / "research"
        scratch.mkdir(parents=True, exist_ok=True)
        try:
            run = self.run(briefs.RESEARCH, scratch, WEB_TOOLS, plan["model"], (limit - spent) / 3, job.cancel)
        except RunError as e:
            job.step(f"No research this time: {e}")
            return spent + e.cost_usd, ""
        if run.cut_off or "http" not in run.text:
            job.step("No research this time: it gave no sources")
            return spent + run.cost_usd, ""
        self.store.insert("review_research", {"id": new_id("rr"), "at": now(), "model": plan["model"],
                                              "text": run.text, "cost_usd": run.cost_usd})
        (folder / "research.md").write_text(run.text, encoding="utf-8")
        return spent + run.cost_usd, run.text

    def _step_check(self, job: Job, folder: Path, plan: dict, held: list[str], result: dict, limit: float,
                    spent: float) -> tuple[float, dict]:
        job.step(f"{cm.label(plan['check_model'])} is checking the review")
        (folder / "review.json").write_text(json.dumps({"items": result["items"]}, indent=1), encoding="utf-8")
        try:
            spent = self._room(plan, "check", limit, spent)
            run = self.run(briefs.check(held + ["review.json"], cm.label(plan["model"])), folder, READ_TOOLS,
                           plan["check_model"], limit - spent, job.cancel)
            spent += run.cost_usd
            if run.cut_off:
                raise RunError(f"the check stopped before it finished: {run.why}", 0)
            checks = read_check(run.text, result["items"])
        except RunError as e:
            return spent + e.cost_usd, {**result, "check_note": f"Not checked: {e}"}
        items = [_checked(i, checks.get(i["id"]), cm.label(plan["check_model"])) for i in result["items"]]
        return spent, {**result, "items": items, "checked": True,
                       "check_note": f"Checked by {cm.label(plan['check_model'])}"}

    # ------------------------------------------------------------------ reading and deciding
    def _row(self, review_id: str) -> dict:
        row = self.store.one("SELECT * FROM instruction_reviews WHERE id = ?", review_id)
        if not row:
            raise ApiError("There is no such review.")
        if row["status"] == "running" and not self.jobs.busy(f"review:{row['scope']}"):
            # Jobs live only as long as the engine: a review still marked running with no job was stopped by a
            # restart, and would otherwise show as running forever.
            row = {**row, "status": "error", "error": "It stopped when skillcheck closed."}
            self.store.update("instruction_reviews", review_id, {"status": row["status"], "error": row["error"]})
        return row

    def latest(self, scope: str) -> dict:
        row = self.store.one("SELECT id FROM instruction_reviews WHERE scope = ? ORDER BY at DESC, rowid DESC LIMIT 1",
                             scope)
        return self.get(row["id"]) if row else {"review": None}

    def get(self, review_id: str) -> dict:
        row = self._row(review_id)
        result = row.get("result") or {}
        live = {f.name: f for f in self._files(row["scope"])} if result else {}
        pieces = result.get("free", {}).get("pieces", [])
        current = {p["id"]: p["hash"] for p in free_checks(list(live.values()))["pieces"]} if live else {}
        changed = sorted({p["file"] for p in pieces if current.get(p["id"]) != p["hash"]})
        decisions = {d["item"]: d for d in self.store.all("SELECT * FROM review_decisions WHERE review_id = ?",
                                                          review_id)}
        return {"review": {k: row[k] for k in ("id", "scope", "status", "model", "check_model", "at", "cost_usd",
                                               "error")},
                "result": result, "decisions": decisions, "changed_files": changed, "applied": row.get("applied")}

    def decide(self, review_id: str, item_id: str, choice: str, note: str) -> dict:
        if choice not in CHOICES:
            raise ApiError(f"choice must be one of {', '.join(CHOICES)}")
        _item, piece = self._item(review_id, item_id)
        self.store.delete("review_decisions", f"{review_id}:{item_id}")
        self.store.insert("review_decisions", {"id": f"{review_id}:{item_id}", "review_id": review_id,
                                               "item": item_id, "choice": choice, "note": note[:4000],
                                               "piece_hash": piece["hash"] if piece else "", "at": now()})
        return self.get(review_id)

    def _item(self, review_id: str, item_id: str) -> tuple[dict, dict | None]:
        result = self._row(review_id).get("result") or {}
        item = next((i for i in result.get("items", []) if i["id"] == item_id), None)
        if not item:
            raise ApiError("That piece isn't in the review.")
        piece = next((p for p in result["free"]["pieces"] if p["id"] == item.get("piece")), None)
        return item, piece

    def talk(self, review_id: str, item_id: str, note: str, model: object = None) -> dict:
        item, piece = self._item(review_id, item_id)
        try:
            chosen = cm.model_for(self.settings, "review", model)
        except cm.ModelError as e:
            raise ApiError(str(e)) from e
        folder = self.root / review_id / "pack"
        if not folder.is_dir():
            raise ApiError("This review's evidence is gone. Run the review again.")

        def work(job: Job) -> dict:
            job.step(f"Asking {cm.label(chosen)} about {item.get('title') or 'this piece'}")
            try:
                run = self.run(briefs.talk(item, piece["text"] if piece else item.get("proposed", ""), note[:4000]),
                               folder, READ_TOOLS, chosen, min(2.0, float(self.settings.get("review_limit_usd"))),
                               job.cancel)
                if run.cut_off:
                    raise RunError(f"It stopped before it answered: {run.why}", run.cost_usd)
                answer = read_talk(run.text)
            except RunError as e:
                raise ApiError(str(e)) from e
            self._revise(review_id, item_id, note, answer, chosen, run.cost_usd)
            return {"review": review_id, "item": item_id, "cost_usd": run.cost_usd}

        return self.jobs.start("review-talk", "Talk a piece through with Claude", review_id, work).view()

    def _revise(self, review_id: str, item_id: str, note: str, answer: dict, model: str, cost: float) -> None:
        row = self._row(review_id)
        result = row["result"]
        items = []
        for i in result["items"]:
            if i["id"] == item_id:
                talk = [*i.get("talk", []), {"note": note, "reply": answer["reply"], "model": model, "at": now(),
                                             "before": {k: i.get(k) for k in ("rec", "advice", "proposed")}}]
                i = {**i, **{k: answer[k] for k in ("rec", "advice", "confidence")},
                     "proposed": answer["proposed"] or i.get("proposed", ""), "talk": talk}
            items.append(i)
        self.store.update("instruction_reviews", review_id, {"result": {**result, "items": items},
                                                             "cost_usd": row["cost_usd"] + cost})

    # ------------------------------------------------------------------ applying
    def _plan(self, review_id: str) -> tuple[dict, dict[str, str], dict[str, ReviewFile]]:
        view = self.get(review_id)
        result = view["result"]
        if not result:
            raise ApiError("That review has no result to apply.")
        choices = {k: d["choice"] for k, d in view["decisions"].items()}
        live = {f.name: f for f in self._files(view["review"]["scope"]) if f.under_review}
        texts = new_texts([p for p in result["free"]["pieces"] if p["file"] in live], result["items"], choices)
        file_of = {p["id"]: p["file"] for p in result["free"]["pieces"]}
        acted = [i for i in result["items"] if choices.get(i["id"]) in ("proposal", "remove")]
        touched = {file_of.get(i.get("piece", "")) for i in acted} | {i.get("target") for i in acted}
        changed = {n: t for n, t in texts.items() if n in live and n in touched and t != live[n].text}
        stale = [n for n in changed if n in view["changed_files"]]
        if stale:
            raise ApiError(f"{', '.join(stale)} changed since the review. Run the review again before applying.")
        return view, changed, live

    def preview(self, review_id: str) -> dict:
        _view, changed, live = self._plan(review_id)
        return {"files": [{"name": n, "before": live[n].text, "after": t} for n, t in changed.items()]}

    def apply(self, review_id: str) -> dict:
        view, changed, live = self._plan(review_id)
        if view["applied"] and not view["applied"].get("undone_at"):
            raise ApiError("This review's changes are applied already. Undo them first to apply again.")
        if not changed:
            raise ApiError("Nothing to apply: no piece is set to change.")
        done: list[dict] = []
        try:
            for name, text in changed.items():
                f = live[name]
                done.append(extra.save(self.memory, f.kind, name, f.path, text))
        except ApiError:
            for change in reversed(done):
                self.memory.changes.undo(change["id"])
            raise
        applied = {"at": now(), "changes": [c["id"] for c in done], "files": list(changed)}
        self.store.update("instruction_reviews", review_id, {"applied": applied})
        return self.get(review_id)

    def undo(self, review_id: str) -> dict:
        applied = self._row(review_id).get("applied")
        if not applied or applied.get("undone_at"):
            raise ApiError("There are no applied changes from this review to undo.")
        for change_id in reversed(applied["changes"]):
            self.memory.changes.undo(change_id)
        self.store.update("instruction_reviews", review_id, {"applied": {**applied, "undone_at": now()}})
        return self.get(review_id)


def _checked(item: dict, check: dict | None, checker: str) -> dict:
    if not check:
        return {**item, "check": {"verdict": "unchecked", "note": f"{checker} said nothing about this piece."}}
    before = {k: item.get(k) for k in check["fix"]}
    return {**item, **check["fix"], "check": {**check, "by": checker, "before": before}}


def _scope(p: dict) -> str:
    return _need(p, "scope")


def _need(p: dict, key: str) -> str:
    value = p.get(key)
    if not isinstance(value, str) or not value:
        raise ApiError(f"Missing {key}")
    return value
