"""The Test tab: test tasks for a skill, a score for a version from waza or Claude Code, and SkillOpt's improvements.

Every command here is started by a person. Neither scorer is a checker and SkillOpt is not in the list of makers, so
no check, setting or workflow can start a paid run."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from .. import plugin_eval, skillopt, waza
from ..ai_keys import anthropic_key
from ..sandbox import box
from ..skill_tasks import SkillTasks, TasksNotWritten, write_tasks, write_tasks_from_idea
from . import answers
from .briefs import baseline_evidence
from .checks import Checks
from .jobs import Job, Jobs
from .makers import Maker, MakeRequest, MakeResult
from .protocol import ApiError
from .settings import Settings
from .store import Store, new_id, now
from .workspace import Workspace


# Who can score a version: its name on a run, and what it is called on screen.
SCORERS = {"waza": "waza", "claude": "Claude Code"}


class SkillOptMaker(Maker):
    """Made for one run by someone who pressed the button; never listed among the makers."""
    id = "skillopt"
    display = "SkillOpt"

    def __init__(self, tasks: SkillTasks, key: str, limit_usd: float) -> None:
        self.tasks, self.key, self.limit_usd = tasks, key, limit_usd

    def make(self, req: MakeRequest) -> MakeResult:
        try:
            out = skillopt.improve(req.workdir, self.tasks, model=req.model, key=self.key, limit_usd=self.limit_usd,
                                   cancel=req.cancel,
                                   step=req.progress)
        except box.BoxError as e:
            return MakeResult(False, error=str(e), cost_usd=e.cost_usd)
        return MakeResult(True, summary=out.summary, cost_usd=out.cost_usd)


class Trials:
    def __init__(self, store: Store, workspace: Workspace, checks: Checks, settings: Settings, jobs: Jobs,
                 improve: Callable[[str, Maker, str], dict]) -> None:
        self.store = store
        self.workspace = workspace
        self.checks = checks
        self.settings = settings
        self.jobs = jobs
        self._improve = improve

    def handlers(self) -> dict[str, Callable[[dict], Any]]:
        return {"trials.get": lambda p: self.get(_need(p, "skill_id")),
                "trials.write_tasks": lambda p: self.write(_need(p, "skill_id"), self._model("write_tasks", p)),
                "trials.score": lambda p: self.score(_need(p, "version_id"), p.get("tool") or "waza",
                                                     self._model("test_skill", p)),
                "trials.improve": lambda p: self.improve(_need(p, "version_id"), self._model("test_skill", p)),
                "trials.answer": lambda p: self.answer(_need(p, "run_id"), _need(p, "task_id"), _need(p, "half")),
                "box.status": lambda p: self.box_status(),
                "box.build": lambda p: self.build()}

    def _model(self, feature: str, p: dict) -> str:
        return self.settings.model(feature, p.get("model"))

    # ------------------------------------------------------------------ queries
    def get(self, skill_id: str) -> dict:
        row = self._row(skill_id)
        runs = self.store.all("SELECT t.*, v.number AS version_number FROM trials t "
                              "JOIN versions v ON v.id = t.version_id WHERE v.skill_id = ? "
                              "ORDER BY t.started_at DESC, t.rowid DESC LIMIT 20", skill_id)
        return {"tasks": {**row["tasks"], "written_at": row["written_at"]} if row else None, "runs": runs}

    def answer(self, run_id: str, task_id: str, half: str) -> dict:
        """One whole answer that the run's result cut short."""
        row = self.store.one("SELECT text FROM answers WHERE run_id = ? AND task_id = ? AND half = ?",
                             run_id, task_id, half)
        if not row:
            raise ApiError("That answer wasn't cut short, or the run is gone")
        return {"text": row["text"]}

    def _row(self, skill_id: str) -> dict | None:
        return self.store.one("SELECT * FROM skill_tasks WHERE id = ?", skill_id)

    def box_status(self) -> dict:
        ready, why = box.available()
        return {"ready": ready, "why": why, "can_build": why == box.NOT_BUILT}

    # ------------------------------------------------------------------ who may be tested
    def _passed(self, version_id: str) -> dict:
        """The skill, if this version passed its check: the box is strong, but it isn't for skills known to be bad."""
        skill = self.workspace.skill(self.workspace.version(version_id)["skill_id"])
        if self.jobs.busy(skill["id"]):
            raise ApiError("Another job is working on this skill. Wait for it to finish, or cancel it.")
        check = self.checks.latest_for_version(version_id)
        if not check or check["verdict"] != "PASS":
            raise ApiError("Only a version that passed its check can be tested")
        return skill

    def _key(self) -> str:
        key = anthropic_key()
        if not key:
            raise ApiError("This needs an Anthropic API key")
        return key

    def _ready(self, version_id: str) -> tuple[dict, SkillTasks, str]:
        skill = self._passed(version_id)
        row = self._row(skill["id"])
        if not row:
            raise ApiError("Write the test tasks first")
        key = self._key()
        ready, why = box.available()
        if not ready:
            raise ApiError(why)
        return skill, SkillTasks.from_json(row["tasks"]), key

    # ------------------------------------------------------------------ jobs
    def write(self, skill_id: str, model: str) -> dict:
        version = self.workspace.latest_version(skill_id)
        skill, key = self._passed(version["id"]), self._key()

        def work(job: Job) -> dict:
            job.step("Claude is writing the test tasks")
            try:
                tasks = write_tasks(self.workspace.version_dir(version), skill["name"], key, job.cancel, model,
                                    matched=bool(self.settings.get("matched_tasks")))
            except TasksNotWritten as e:
                if job.cancelled():
                    job.step(str(e))         # a cancelled job has no error line, and this may say what was spent
                raise ApiError(str(e)) from e
            with self.store.transaction():
                self.store.delete("skill_tasks", skill_id)
                self.store.insert("skill_tasks", {"id": skill_id, "tasks": tasks.to_json(), "written_at": now()})
            job.emit("skill.changed", {"skill_id": skill_id})
            return {"cost_usd": tasks.cost_usd}

        return self.jobs.start("write-tasks", f"Write test tasks for {skill['name']}", skill_id, work,
                               claims=[skill_id]).view()

    def score(self, version_id: str, tool: str, model: str) -> dict:
        if tool not in SCORERS:
            raise ApiError(f"There is no tool called {tool!r} to test with")
        skill, tasks, key = self._ready(version_id)
        scorer = plugin_eval.score if tool == "claude" else waza.score
        version = self.workspace.version(version_id)

        def work(job: Job) -> dict:
            run_id = new_id("tr")
            self.store.insert("trials", {"id": run_id, "version_id": version_id, "status": "running",
                                         "tool": tool, "started_at": now()})
            job.emit("skill.changed", {"skill_id": skill["id"]})
            ended: dict[str, Any] = {"status": "error", "error": "It stopped unexpectedly"}
            whole: list[dict] = []
            try:
                result = scorer(Path(self.workspace.version_dir(version)), skill["name"], tasks, model=model, key=key,
                                    limit_usd=self.settings.get("box_limit_usd"), cancel=job.cancel, step=job.step)
                result, whole = answers.split(run_id, result)
                ended = {"status": "done", "error": "", "result": result, "cost_usd": result["cost_usd"]}
                return {"trial": run_id}
            except box.BoxError as e:
                ended = {"status": "cancelled" if job.cancelled() else "error", "error": str(e),
                         "cost_usd": e.cost_usd}
                raise ApiError(str(e)) from e
            finally:
                with self.store.transaction():
                    self.store.update("trials", run_id, {**ended, "finished_at": now()})
                    for row in whole if ended["status"] == "done" else []:
                        self.store.insert("answers", row)
                job.emit("skill.changed", {"skill_id": skill["id"]})

        title = f"Test {skill['name']} v{version['number']} with {SCORERS[tool]}"
        return self.jobs.start("score", title, skill["id"], work, claims=[skill["id"]]).view()

    def improve(self, version_id: str, model: str) -> dict:
        """SkillOpt's run; `model` (MakeRequest.model) is its worker."""
        _skill, tasks, key = self._ready(version_id)
        return self._improve(version_id, SkillOptMaker(tasks, key, self.settings.get("box_limit_usd")), model)

    # ------------------------------------------------------------------ drafting a new skill from misses
    def check_draft(self) -> None:
        """Refuses at once what would stop a draft from misses, before anything is paid for."""
        self._key()
        ready, why = box.available()
        if not ready:
            raise ApiError(why)

    def draft_misses(self, job: Job, name: str, description: str) -> tuple[SkillTasks, list[dict]]:
        """Test tasks written from the description, and what Claude Code missed on the practice ones with no skill."""
        key = self._key()
        job.step("Claude is writing test tasks from the description")
        tasks = None
        try:
            tasks = write_tasks_from_idea(name, description, key, job.cancel, self.settings.model("write_tasks"),
                                          matched=bool(self.settings.get("matched_tasks")))
            if tasks.unfair:                        # its misses would be the box's, not the job's
                job.step(f"The sealed box can't try this job fairly ({tasks.unfair}), so the skill is written from "
                         f"the description alone (${tasks.cost_usd:.2f} spent on tasks)")
                return tasks, []
            found = plugin_eval.baseline(tasks, model=self.settings.model("test_skill"), key=key,
                                         limit_usd=self.settings.get("box_limit_usd"), cancel=job.cancel,
                                         step=job.step)
        except (TasksNotWritten, box.BoxError) as e:
            # The box's message bills only the box, and a cancelled job has no error line: say the whole bill.
            said = f"{e} (writing the tasks cost ${tasks.cost_usd:.2f})" if tasks else str(e)
            if job.cancelled():
                job.step(said)
            raise ApiError(said) from e
        evidence = baseline_evidence(found["tasks"])
        missed = sum(len(e["missed"]) for e in evidence)
        spent = f"${tasks.cost_usd + found['cost_usd']:.2f} spent on tasks and the box"
        job.step(f"With no skill, Claude Code missed {missed} check{'s' if missed != 1 else ''} on the practice "
                 f"tasks ({spent})" if missed else
                 f"With no skill, Claude Code met every check on the practice tasks, so the skill is written from the "
                 f"description alone ({spent})")
        return tasks, evidence

    def keep_tasks(self, skill_id: str, tasks: SkillTasks) -> None:
        """A drafted skill keeps the tasks it was drafted from, so its gate and exam tasks stay unseen for its tests."""
        self.store.insert("skill_tasks", {"id": skill_id, "tasks": tasks.to_json(), "written_at": now()})

    def build(self) -> dict:
        def work(job: Job) -> None:
            job.step("Building the sealed box")
            try:
                box.build(lambda line: job.step(line.strip()[:160]) if line.strip() else None, job.cancel)
            except box.BoxError as e:
                raise ApiError(str(e)) from e

        return self.jobs.start("build-box", "Build the sealed box", "box", work, claims=["box"]).view()


def _need(p: dict, key: str) -> str:
    value = p.get(key)
    if not isinstance(value, str) or not value:
        raise ApiError(f"Missing {key}")
    return value
