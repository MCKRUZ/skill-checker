"""Make & improve stage: hand a scratch copy of a skill to a maker; a changed copy becomes a new version.

The original version is never touched. A blocked skill is never handed to a maker (its findings are security
findings, and its text may be hostile). New versions start in the `imported` stage: nothing a maker writes counts
as approved until it has been checked.
"""
from __future__ import annotations

import json
import re
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Callable

from .briefs import create_brief, improve_brief, test_evidence
from .checks import STAGE_FOR_VERDICT, Checks
from .jobs import Job
from .makers import AGENT_CONFIG, Maker, MakeRequest, MakeResult
from .picking import lost_requests, with_description_of
from .protocol import ApiError
from .settings import Settings
from .settled import Settled
from .store import Store, new_id, now
from .workspace import Workspace, digest
from .. import skill_settings, trigger_words
from ..adapters.builtin import read_text
from ..runner import remove_tree
from ..skill_listing import LISTING_LIMIT, hidden, listed_text
from ..targets import load_skill, parse_frontmatter

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}\Z")


class Improver:
    def __init__(self, store: Store, workspace: Workspace, checks: Checks, settings: Settings, home: Path,
                 makers: Callable[[], list[Maker]], settled: Settled) -> None:
        self.store = store
        self.workspace = workspace
        self.checks = checks
        self.settings = settings
        self.logs = home / "makes"
        self._makers = makers
        self.settled = settled

    # ------------------------------------------------------------------ queries
    @property
    def makers(self) -> dict[str, Maker]:
        return {m.id: m for m in self._makers()}

    def list_makers(self) -> list[dict]:
        return [m.info() for m in self.makers.values()]

    def maker(self, maker_id: str | None) -> Maker:
        maker = self.makers.get(maker_id or self.settings.get("maker"))
        if not maker:
            raise ApiError(f"No such maker: {maker_id}")
        ok, why = maker.available()
        if not ok:
            raise ApiError(f"{maker.display} isn't available: {why}")
        return maker

    def for_skill(self, skill_id: str) -> list[dict]:
        return self.store.all("SELECT * FROM makes WHERE skill_id = ? ORDER BY started_at DESC", skill_id)

    def improvable(self, version_id: str) -> dict:
        """The finished check a maker would work from, or an ApiError saying why it can't."""
        check = self.checks.latest_for_version(version_id)
        if not check:
            raise ApiError("Check this version first: the maker works from its findings")
        if check["verdict"] == "BLOCK":
            raise ApiError("Blocked skills are not handed to a maker. Fix the security findings at the source "
                           "and import it again.")
        return check

    # ------------------------------------------------------------------ improve
    def improve(self, job: Job, version_id: str, maker_id: str | None, model: str) -> dict:
        return self.improve_with(job, version_id, self.maker(maker_id), model)

    def _test_evidence(self, version_id: str, skill_id: str) -> list[dict]:
        """What the practice tasks of this version's latest finished test run showed, on the current test tasks."""
        tasks = self.store.one("SELECT * FROM skill_tasks WHERE id = ?", skill_id)
        run = self.store.one("SELECT * FROM trials WHERE version_id = ? AND status = 'done' "
                             "ORDER BY finished_at DESC, rowid DESC LIMIT 1", version_id)
        if not tasks or not run or not run.get("result"):
            return []
        groups = {t["id"]: (t["group"], t["prompt"]) for t in tasks["tasks"]["tasks"]}
        return test_evidence(run["result"], groups)

    def improve_with(self, job: Job, version_id: str, maker: Maker, model: str) -> dict:
        """Runs in a job thread. Returns the make row; `to_version_id` is set when the maker changed the skill."""
        version = self.workspace.version(version_id)
        skill = self.workspace.skill(version["skill_id"])
        check = self.improvable(version_id)
        listed = _frontmatter(Path(version["path"]))
        keep = trigger_words.words(listed_text(listed)[:LISTING_LIMIT])
        evidence = self._test_evidence(version_id, skill["id"])
        brief = improve_brief(skill["name"], self.checks.report(check["id"])["report"], keep, evidence)
        workdir = self.workspace.scratch_copy(version, "improve")
        make_id = self._start_row(job, skill["id"], maker, "improve", version_id)
        self.store.update("skills", skill["id"], {"stage": "improving", "updated_at": now()})
        try:
            result = self._run(job, maker, workdir, brief, "improve", model)
            new_version = None
            if result.ok:
                problem = self._validate(workdir) or _dropped(listed, workdir) or _resettled(listed, workdir)
                if problem:
                    result = MakeResult(False, summary=result.summary, error=problem, cost_usd=result.cost_usd,
                                        log=result.log)
                else:
                    result = self._keep_picking(job, version, workdir, result)
                if result.ok and digest(workdir) != version["digest"]:
                    new_version = self.workspace.add_version(
                        skill["id"], workdir, created_by=maker.id, parent_id=version_id,
                        note=_note(f"Improved by {maker.display}", result), practised=bool(evidence))
        except BaseException as e:
            # The skill must not stay "improving", nor the make "running", until the app restarts.
            self.store.update("skills", skill["id"], {"stage": STAGE_FOR_VERDICT.get(check["verdict"], "needs_review"),
                                                      "updated_at": now()})
            self._finish_row(make_id, MakeResult(False, error=f"{type(e).__name__}: {e}"), None)
            job.emit("skill.changed", {"skill_id": skill["id"]})
            raise
        finally:
            remove_tree(workdir.parent)
        stage = "imported" if new_version else STAGE_FOR_VERDICT.get(check["verdict"], "needs_review")
        self.store.update("skills", skill["id"], {"stage": stage, "updated_at": now()})
        row = self._finish_row(make_id, result, new_version)
        # SkillOpt is no Improve maker: that it gained nothing on the test tasks says nothing about the findings.
        if row["status"] == "no_change" and maker.id in self.makers and not (result.untested or job.cancelled()):
            self.settled.nothing(version_id, row)
        job.emit("skill.changed", {"skill_id": skill["id"]})
        return row

    def _keep_picking(self, job: Job, version: dict, workdir: Path, result: MakeResult) -> MakeResult:
        """Put the old description back if Claude picks the skill worse with the new one. The rest of the rewrite
        stays. Needs the requests a check asked, so it does nothing for a skill checked with Claude checks off."""
        old = self.workspace.load(version)
        new = load_skill(workdir, workdir.parent)
        requests = self.checks.picking_requests(version) if self.settings.get("llm") else []
        if not requests or not old.frontmatter or hidden(old.frontmatter) \
                or listed_text(old.frontmatter) == listed_text(new.frontmatter):
            return result
        job.step("Testing whether Claude still picks the skill")
        untested = False
        try:
            lost = lost_requests(old, new, requests, self.settings.model("checks"), job.cancelled)
            why = f"with the new one Claude got {len(lost)} request(s) wrong that it used to get right" if lost else ""
        except Exception as e:  # noqa: BLE001  untested wording must not go in, and the paid rewrite is worth keeping
            why, untested = f"the new one could not be tested ({type(e).__name__})", True
        if not why or job.cancelled():
            return result
        path = workdir / "SKILL.md"
        newline = "\r\n" if b"\r\n" in path.read_bytes() else "\n"
        text = with_description_of(read_text(Path(version["path"]) / "SKILL.md"), read_text(path))
        path.write_text(text, encoding="utf-8", newline=newline)
        return replace(result, untested=untested,
                       summary=f"{result.summary}\n- skillcheck put the old description back: {why}.")

    # ------------------------------------------------------------------ create
    @staticmethod
    def check_request(name: str, description: str) -> None:
        """What a new skill's request must be, checked before anything runs."""
        if not SLUG.match(name):
            raise ApiError("Name must be lowercase letters, digits and hyphens (for example pdf-forms)")
        if not description.strip():
            raise ApiError("Describe what the skill should do")

    def create(self, job: Job, name: str, description: str, maker_id: str | None, model: str,
               evidence: list[dict] | None = None) -> dict:
        """Runs in a job thread. A maker writes a new skill from a description, and from what Claude Code missed
        without one when there is `evidence`; it becomes a skill of its own."""
        self.check_request(name, description)
        maker = self.maker(maker_id)
        workdir = self.workspace.root / "_new" / new_id("new") / name
        workdir.mkdir(parents=True)
        make_id = self._start_row(job, None, maker, "create", None)
        skill = None
        try:
            result = self._run(job, maker, workdir, create_brief(name, description, evidence), "create", model)
            problem = self._validate(workdir) if result.ok else ""
            if problem:
                result = MakeResult(False, summary=result.summary, error=problem, cost_usd=result.cost_usd,
                                    log=result.log)
            if result.ok:
                skill = self.workspace.create_made(name, workdir, description, maker.id,
                                                   note=_note(f"Written by {maker.display}", result),
                                                   practised=bool(evidence))
        finally:
            remove_tree(workdir.parent)
        if skill:
            self.store.update("makes", make_id, {"skill_id": skill["id"]})
            job.emit("skill.changed", {"skill_id": skill["id"]})
        version = self.workspace.latest_version(skill["id"]) if skill else None
        return self._finish_row(make_id, result, version)

    # ------------------------------------------------------------------ helpers
    def _run(self, job: Job, maker: Maker, workdir: Path, brief: str, mode: str, model: str) -> MakeResult:
        job.step(f"{maker.display} is working on the skill")
        req = MakeRequest(workdir=workdir, brief=brief, mode=mode, timeout=self.settings.get("maker_timeout"),
                          model=model, budget_usd=self.settings.get("maker_budget_usd"),
                          cancel=job.cancel, progress=lambda text: job.step(f"{maker.display}: {text}"))
        stash = _stash_agent_config(workdir)
        try:
            return maker.make(req)
        finally:
            _restore_agent_config(workdir, stash)

    @staticmethod
    def _validate(workdir: Path) -> str:
        if not (workdir / "SKILL.md").is_file():
            return "The maker left no SKILL.md, so the result was discarded"
        return ""

    def _start_row(self, job: Job, skill_id: str | None, maker: Maker, mode: str, from_version: str | None) -> str:
        make_id = new_id("mk")
        self.store.insert("makes", {"id": make_id, "skill_id": skill_id, "maker": maker.id, "mode": mode,
                                    "from_version_id": from_version, "status": "running", "job_id": job.id,
                                    "started_at": now()})
        return make_id

    def _finish_row(self, make_id: str, result: MakeResult, version: dict | None) -> dict:
        self.logs.mkdir(parents=True, exist_ok=True)
        log_path = self.logs / f"{make_id}.json"
        log_path.write_text(json.dumps({"summary": result.summary, "error": result.error, "steps": result.log},
                                       indent=1), encoding="utf-8")
        if version:
            status = "done"
        elif result.ok:
            status = "no_change"
        else:
            status = "cancelled" if result.error.startswith("Cancelled") else "error"
        return self.store.update("makes", make_id, {
            "status": status, "to_version_id": version["id"] if version else None, "summary": result.summary,
            "error": result.error, "cost_usd": result.cost_usd, "log_path": str(log_path),
            "finished_at": now()}) or {}


def _frontmatter(folder: Path) -> dict:
    return parse_frontmatter(read_text(folder / "SKILL.md"))[0]


def _dropped(before: dict, workdir: Path) -> str:
    """Why a maker's shorter description can't be kept, or "" if it kept every word people ask for the skill with."""
    after = _frontmatter(workdir)
    if before and not after:
        return "The maker left SKILL.md without readable frontmatter, so the result was discarded"
    gone = trigger_words.lost(before, after)
    return (f"The maker shortened the description and dropped words people use to ask for the skill: "
            f"{', '.join(gone)}. Claude would stop picking it for those requests, so the result was discarded."
            if gone else "")


def _resettled(before: dict, workdir: Path) -> str:
    """Why a maker's version can't be kept when it touched a setting Claude Code obeys, or "" if it left them alone."""
    names = skill_settings.changed(before, _frontmatter(workdir))
    return (f"The maker changed settings Claude Code reads at the top of SKILL.md: {', '.join(names)}. The skill would "
            "load or run differently, so the result was discarded." if names else "")


def _note(prefix: str, result: MakeResult) -> str:
    cost = f" (${result.cost_usd:.2f})" if result.cost_usd is not None else ""
    first = result.summary.strip().splitlines()[0].lstrip("-• ").strip() if result.summary.strip() else ""
    return f"{prefix}{cost}" + (f": {first[:200]}" if first else "")


def _stash_agent_config(workdir: Path) -> Path:
    """Move agent configuration shipped with the skill (hooks, MCP servers, instruction files) out of the
    working copy, so the maker that runs there can't load it."""
    stash = workdir.parent / f"_agent_config_{workdir.name}"
    stash.mkdir()
    for name in AGENT_CONFIG:
        if (workdir / name).exists() or (workdir / name).is_symlink():
            shutil.move(str(workdir / name), str(stash / name))
    return stash


def _restore_agent_config(workdir: Path, stash: Path) -> None:
    """Drop any agent configuration the maker wrote, then put the skill's own back unchanged."""
    for name in AGENT_CONFIG:
        target = workdir / name
        if target.is_dir() and not target.is_symlink():
            if not remove_tree(target):
                raise OSError(f"Could not remove the agent configuration the maker wrote at {target}")
        elif target.exists() or target.is_symlink():
            target.unlink()
        if (stash / name).exists():
            shutil.move(str(stash / name), str(target))
    remove_tree(stash)
