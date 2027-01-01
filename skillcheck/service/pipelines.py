"""The continuous workflow: check a skill, improve it while the checkers say it needs work, re-check each new
version, and stop at a clear outcome.

Outcomes:
  approved      the latest version passed (and, with auto_install on, was installed)
  blocked       a checker found a security problem (never improved automatically)
  incomplete    too few checkers could run to judge it; improving the skill wouldn't help
  needs_review  still REVIEW and auto-improve is off or out of attempts
  no_progress   an improvement didn't raise the score, so another attempt would likely waste tokens
  nothing_to_change  improving found nothing worth changing, now or the last time with nothing changed since
  maker_failed  the maker errored, or its change was undone because it could not be tested
  cancelled
A run over several skills skips those marked "nothing worth changing" and those with a new version waiting for a
choice; naming one skill runs it anyway. Skills are processed one after another so a workflow over a whole library never floods the machine.
"""
from __future__ import annotations

from .checks import Checks
from .improve import Improver
from .installs import Installs
from .jobs import Job
from .protocol import ApiError
from .settings import Settings
from .settled import Settled
from .store import Store, new_id, now
from .workspace import Workspace


SCORE_KEYS = ("security", "quality", "reputation", "live")    # the 0-100 scores; `scores` also holds counts


def overall(scores: dict | None) -> float | None:
    values = [v for k in SCORE_KEYS if isinstance(v := (scores or {}).get(k), (int, float)) and not isinstance(v, bool)]
    return sum(values) / len(values) if values else None


class Pipelines:
    def __init__(self, store: Store, workspace: Workspace, checks: Checks, improver: Improver,
                 settings: Settings, installs: Installs, settled: Settled) -> None:
        self.store = store
        self.workspace = workspace
        self.checks = checks
        self.improver = improver
        self.settings = settings
        self.installs = installs
        self.settled = settled

    def policy(self, overrides: dict) -> dict:
        s = self.settings.all()
        policy = {"auto_improve": s["auto_improve"], "max_improve_attempts": s["max_improve_attempts"],
                  "maker": s["maker"], "auto_install": s["auto_install"]}
        for key in policy:
            if key in overrides:
                policy[key] = self.settings._validate(key, overrides[key])
        return policy

    def for_skill(self, skill_id: str) -> list[dict]:
        return self.store.all("SELECT * FROM pipelines WHERE skill_id = ? ORDER BY started_at DESC", skill_id)

    def run_many(self, job: Job, skill_ids: list[str], overrides: dict) -> list[dict]:
        policy = self.policy(overrides)
        rows = []
        for n, skill_id in enumerate(skill_ids, 1):
            if job.cancelled():
                break
            skill = self.workspace.skill(skill_id)
            job.subject = skill_id              # progress events and the job view follow the skill in hand
            state = self.settled.state(skill_id)["state"] if len(skill_ids) > 1 else "open"
            if state != "open":
                rows.append({"skill_id": skill_id, "status": "skipped", "why": state})
                continue
            job.step(f"Skill {n} of {len(skill_ids)}: {skill['name']}")
            rows.append(self.run(job, skill_id, policy))
        return rows

    def run(self, job: Job, skill_id: str, policy: dict) -> dict:
        pid = new_id("pl")
        steps: list[dict] = []
        self.store.insert("pipelines", {"id": pid, "skill_id": skill_id, "status": "running", "policy": policy,
                                        "steps": steps, "started_at": now()})
        version = self.workspace.latest_version(skill_id)
        attempts = 0
        previous: float | None = None
        outcome = "cancelled"
        try:
            while not job.cancelled():
                check = self.checks.run(job, version["id"])
                job.emit("skill.changed", {"skill_id": skill_id})
                steps.append({"kind": "check", "version_id": version["id"], "check_id": check["id"],
                              "verdict": check["verdict"], "score": overall(check.get("scores"))})
                self._save(pid, steps)
                outcome = self._decide(check, policy, attempts, previous)
                if outcome == "improve" and self.settled.holds(version["id"]):
                    outcome = "nothing_to_change"
                if outcome != "improve" or job.cancelled():
                    break
                attempts += 1
                make = self.improver.improve(job, version["id"], policy["maker"], self.settings.model("improve_auto"))
                steps.append({"kind": "improve", "version_id": version["id"], "make_id": make.get("id"),
                              "status": make.get("status"), "to_version_id": make.get("to_version_id"),
                              "cost_usd": make.get("cost_usd")})
                self._save(pid, steps)
                if make.get("status") != "done":
                    outcome = ("cancelled" if make.get("status") == "cancelled" else
                               "nothing_to_change" if self.settled.holds(version["id"]) else "maker_failed")
                    break
                previous = overall(check.get("scores"))
                version = self.workspace.version(make["to_version_id"])
            if job.cancelled():
                outcome = "cancelled"
            elif outcome == "approved" and policy["auto_install"]:
                job.step("Installing the approved version")
                installed = self.installs.install(version["id"])
                steps.append({"kind": "install", "version_id": version["id"], "install_id": installed["id"],
                              "target_path": installed["target_path"]})
        except Exception as e:  # one skill's failure ends its workflow, not the whole run
            steps.append({"kind": "error", "error": str(e) if isinstance(e, ApiError) else f"{type(e).__name__}: {e}"})
            outcome = "error"
        row = self.store.update("pipelines", pid, {"status": outcome, "steps": steps, "finished_at": now()})
        job.emit("skill.changed", {"skill_id": skill_id})
        return row or {}

    @staticmethod
    def _decide(check: dict, policy: dict, attempts: int, previous: float | None) -> str:
        verdict = check.get("verdict")
        if check.get("status") == "cancelled":
            return "cancelled"
        if verdict == "PASS":
            return "approved"
        if verdict == "BLOCK":
            return "blocked"
        if verdict != "REVIEW":
            return "incomplete"
        score = overall(check.get("scores"))
        if previous is not None and (score is None or score <= previous):
            return "no_progress"
        if not policy["auto_improve"] or attempts >= policy["max_improve_attempts"]:
            return "needs_review"
        return "improve"

    def _save(self, pid: str, steps: list[dict]) -> None:
        self.store.update("pipelines", pid, {"steps": steps})
