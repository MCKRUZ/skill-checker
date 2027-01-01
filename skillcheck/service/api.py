"""The methods the desktop app can call. Each one validates its params (they come from the UI) and either
answers at once or starts a background job and returns its id."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

from .. import __version__, claude_code, price_feed
from ..adapters import ALL_ADAPTERS, Context
from ..ai_keys import anthropic_key, openrouter_key
from .checks import Checks
from .diffs import diff_folders
from .discover import search_skills_sh
from .improve import Improver
from .installs import Installs
from .file_changes import FileChanges
from .hook_detail import HookDetail
from .hook_claude_fix import HookClaudeFix
from .hook_fixes import HookFixes
from .hook_try import HookTry
from .hook_explainer import HookExplainer
from .hook_review import HookReview
from .hooks import Hooks
from .insights import Insights
from .instruction_review import InstructionReview
from .memory import Memory
from .packs import Packs
from .parts import Parts
from .permissions import Permissions
from .profiles import Profiles
from .projects import Projects
from .skill_inventory import SkillInventory
from .jobs import Jobs
from ..recipes import recipe_adapters
from .makers import Maker, all_makers
from .recipes import Recipes
from .pipelines import Pipelines
from .protocol import ApiError, Channel
from .looks import Looks
from .provenance import Provenance
from .recovery import recover
from .reorg import ACTIONS, MODES, Reorg
from .settings import Settings
from .settled import Settled
from .store import Store
from .mcp_api import McpApi
from .switch_api import SwitchApi
from .table_export import save_csv
from .toolsetup import install as install_tool, installable
from .connector_switch import ConnectorSwitch
from .missing_tools import known_tools
from .page_reads import PageReads
from .session_facts import SessionFacts
from .session_grades import SessionGrades
from .setup_api import SetupApi
from .setup_view import SetupView
from .token_usage import TokenUsage
from .trials import Trials
from .usage import Usage
from .workspace import Workspace, app_home

MAX_FILE_BYTES = 512_000
MAX_REASON_CHARS = 500


def need(params: dict, key: str, kind: type = str) -> Any:
    value = params.get(key)
    if not isinstance(value, kind) or (kind is str and not value.strip()):
        raise ApiError(f"Missing or invalid '{key}'")
    return value


def _hook_ref(p: dict) -> tuple[str, str, int, int, str]:
    """Which hook a change is about: its file, event, place in the event's list, and the version the page saw."""
    return need(p, "file"), need(p, "event"), need(p, "group", int), need(p, "index", int), need(p, "version")


def _fix_ref(p: dict, codes_needed: bool = True) -> tuple[str, str, list, dict]:
    """Which hook to fix, the version the page saw, which fixes (none: try it as it is), and their options."""
    codes = need(p, "codes", list) if codes_needed else p.get("codes") or []
    return need(p, "id"), need(p, "version"), codes, p.get("options") or {}


DAY_RANGES = (7, 30, 90, 365, 0)


def _days(params: dict) -> int:
    """A usage window in days, 0 for all time."""
    days = params.get("days", 30)
    if days not in DAY_RANGES or isinstance(days, bool):
        raise ApiError(f"'days' must be one of {', '.join(map(str, DAY_RANGES))}")
    return days


def _optional_text(params: dict, key: str) -> str | None:
    value = params.get(key)
    if value is not None and not isinstance(value, str):
        raise ApiError(f"Invalid '{key}'")
    return value


def _check_prices() -> dict:
    """skillcheck's price lists against Anthropic's pricing page; changes nothing."""
    try:
        return price_feed.check()
    except price_feed.PriceCheckError as e:
        raise ApiError(str(e)) from e


class Service:
    def __init__(self, channel: Channel, home: Path | None = None, makers: list[Maker] | None = None,
                 claude_home: Path | None = None, plugin_cli=None) -> None:
        self.home = home or app_home()
        self.home.mkdir(parents=True, exist_ok=True)
        self.channel = channel
        self.pages = PageReads()
        channel.before_event = self.pages.on_event
        self.store = Store(self.home / "app.db")
        self.settings = Settings(self.store)
        self.workspace = Workspace(self.store, self.home)
        self.jobs = Jobs(channel)
        recover(self.store, self.workspace)
        user_home = claude_home or Path.home()
        self.provenance = Provenance(self.store, self.settings, user_home, on_set=self._label_set)
        self.checks = Checks(self.store, self.workspace, self.settings, self.home,
                             Looks(self.store, self.settings, self.provenance.surely_made),
                             known_tools=lambda: known_tools(self.facts, user_home, self.settings))
        self.settled = Settled(self.store, self.workspace, self.checks, self.settings)
        self.recipes = Recipes(self.home / "recipes")
        fixed = makers
        self.improver = Improver(self.store, self.workspace, self.checks, self.settings, self.home,
                                 (lambda: all_makers(self.recipes.folder)) if fixed is None else (lambda: fixed),
                                 self.settled)
        self.installs = Installs(self.store, self.workspace, self.checks, self.settings, self.home)
        self.pipelines = Pipelines(self.store, self.workspace, self.checks, self.improver, self.settings,
                                   self.installs, self.settled)
        self.trials = Trials(self.store, self.workspace, self.checks, self.settings, self.jobs, self._improve)
        self.reorg = Reorg(self.store, self.workspace, self.installs, user_home, self.home)
        self.packs = Packs(self.store, user_home, self.home)
        self.switches = SwitchApi(self.store, self.workspace, self.jobs, user_home, self.home, self._skill_rows,
                                  plugin_cli)
        self.servers = McpApi(self.store, self.jobs, self.switches.log, user_home, self.settings)
        self.usage = Usage(self.store, user_home / ".claude" / "projects",
                           loaded=lambda: claude_code.find_skills(user_home), switch_source=self.switches.events)
        self.tokens = TokenUsage(self.store, user_home / ".claude" / "projects")
        self.facts = SessionFacts(self.store, user_home / ".claude" / "projects")
        self.insights = Insights(user_home / ".claude" / "usage-data", self.tokens.session_totals)
        self.inventory = SkillInventory(self.store, self.switches, self.usage, self._latest_check, user_home,
                                        self.provenance.label)
        self.projects = Projects(user_home, self.switches.plugins.state)
        self.files = files = FileChanges(self.store, self.home)
        self.parts = Parts(user_home, self.switches.plugins.state, files)
        self.memory = Memory(user_home, files)
        self.review = InstructionReview(self.store, self.settings, self.jobs, self.memory, self.insights, self.home)
        self.hooks = Hooks(self.store, user_home, self.switches.plugins.state, self.switches.log)
        self.hook_detail = HookDetail(self.store, self.hooks, self.facts, self.jobs,
                                      known=lambda: known_tools(self.facts, user_home, self.settings))
        self.hook_explainer = HookExplainer(self.hook_detail, self.settings, self.jobs, self.facts, self.pages.wait)
        self.hook_review = HookReview(self.store, self.hook_detail, self.facts)
        self.hook_fixes = HookFixes(self.hooks)
        self.hook_claude_fix = HookClaudeFix(self.store, self.hook_fixes, self.hook_detail, files, self.settings,
                                             self.jobs)
        self.hook_try = HookTry(self.hook_fixes, self.hook_claude_fix)
        self.permissions = Permissions(self.store, user_home, self.switches.log)
        self.connectors = ConnectorSwitch(self.switches.log, user_home)
        self.grading = SessionGrades(self.store, user_home, self.settings, self.jobs,
                                     lambda: self.insights.sessions()["judged"])
        view = SetupView(self.store, self.facts, self.connectors, user_home, sources={
            "inventory": lambda: self.inventory.list(), "memory": self.memory.list, "hooks": self.hooks.list,
            "totals": self.tokens.session_totals, "cost_since": self.tokens.cost_since,
            "budget": lambda: self.settings.get("five_hour_budget_usd"),
            "outcomes": self.grading.outcomes, "grading": self.grading.estimate,
            "known_tools": lambda: known_tools(self.facts, user_home, self.settings)})
        self.setup = SetupApi(view, self.connectors, self.settings, self.hooks, self.servers, self.switches)
        self.profiles = Profiles(self.store, self.jobs, self.switches.log, self.switches.skills, self.switches.plugins,
                                 self.servers.switch, user_home, self._skill_rows)

    def handlers(self) -> dict[str, Callable[[dict], Any]]:
        return {
            "app.info": self.app_info,
            "settings.get": lambda p: self.settings.all(),
            "settings.update": lambda p: self.settings.update(need(p, "changes", dict)),
            "claude.models": lambda p: self.settings.models(),
            "claude.check_prices": lambda p: _check_prices(),
            "tools.list": self.tools_list,
            "tools.install": self.tools_install,
            "skills.list": self.skills_list,
            "skills.inventory": lambda p: self.inventory.list(),
            **self.provenance.handlers(self.jobs, lambda: self.inventory.list()["skills"]),
            "projects.list": lambda p: self.projects.list(),
            "parts.list": lambda p: self.parts.list(p.get("kind")),
            "parts.get": lambda p: self.parts.get(p.get("kind"), need(p, "file")),
            "parts.save": lambda p: self.parts.save(p.get("kind"), need(p, "file"), need(p, "text"),
                                                    need(p, "version")),
            "parts.aside": lambda p: self.parts.set_aside(p.get("kind"), need(p, "file"), need(p, "version")),
            "parts.undo": lambda p: self.parts.changes.undo(need(p, "change_id")),
            "memory.list": lambda p: self.memory.list(),
            "memory.get": lambda p: self.memory.get(need(p, "file")),
            "memory.save": lambda p: self.memory.save(need(p, "file"), need(p, "text"), need(p, "version")),
            "memory.aside": lambda p: self.memory.set_aside(need(p, "file"), need(p, "version")),
            "memory.undo": lambda p: self.memory.changes.undo(need(p, "change_id")),
            "hooks.list": lambda p: self._hooks_list(),
            "hooks.turn_off": lambda p: self.hooks.turn_off(*_hook_ref(p)),
            "hooks.put_back": lambda p: self.hooks.put_back(need(p, "aside_id")),
            "hooks.edit": lambda p: self.hooks.edit(*_hook_ref(p), need(p, "changes", dict)),
            "hooks.undo": lambda p: self.hooks.undo(need(p, "change_id")),
            "hooks.detail": lambda p: self.hook_detail.detail(need(p, "id")),
            "hooks.explain": lambda p: self.hook_detail.explain(need(p, "id"),
                                                                self.settings.model("explain_hook", p.get("model"))),
            "hooks.explain_status": lambda p: self.hook_explainer.status(),
            "hooks.explain_all": lambda p: self.hook_explainer.start(),
            "hooks.explain_stop": lambda p: self.hook_explainer.stop(),
            "hooks.review": lambda p: self.hook_review.board(),
            "hooks.keep": lambda p: self.hook_review.keep(need(p, "id"), str(p.get("reason") or "")),
            "hooks.unkeep": lambda p: self.hook_review.unkeep(need(p, "id")),
            "hooks.fixes": lambda p: self.hook_fixes.fixes(need(p, "id")),
            "hooks.fix_preview": lambda p: self.hook_fixes.preview(*_fix_ref(p)),
            "hooks.fix_apply": lambda p: self.hook_fixes.apply(*_fix_ref(p)),
            "hooks.fix_try": lambda p: self.hook_try.trial(*_fix_ref(p, codes_needed=False)),
            "hooks.fix_claude": lambda p: self.hook_claude_fix.status(need(p, "id")),
            "hooks.fix_claude_ask": lambda p: self.hook_claude_fix.start(need(p, "id"),
                                                                         self.settings.model("fix_hook", p.get("model"))),
            "hooks.fix_claude_apply": lambda p: self.hook_claude_fix.apply(need(p, "id"), need(p, "version")),
            "hooks.script_undo": lambda p: self.hook_claude_fix.undo_script(need(p, "change_id")),
            "permissions.list": lambda p: self.permissions.list(),
            "permissions.get": lambda p: self.permissions.get(need(p, "file")),
            "permissions.add": lambda p: self.permissions.add(need(p, "file"), need(p, "list"), need(p, "rule")),
            "permissions.remove": lambda p: self.permissions.remove(need(p, "file"), need(p, "list"),
                                                                    need(p, "index", int), need(p, "version")),
            "permissions.undo": lambda p: self.permissions.undo(need(p, "change_id")),
            "profiles.list": lambda p: self.profiles.list(),
            "profiles.get": lambda p: self.profiles.get(need(p, "profile_id")),
            "profiles.capture": lambda p: self.profiles.capture(need(p, "name"), need(p, "scope"),
                                                                need(p, "kinds", list)),
            "profiles.update": lambda p: self.profiles.update(need(p, "profile_id"), p.get("name"), p.get("items")),
            "profiles.delete": lambda p: self.profiles.delete(need(p, "profile_id")),
            "profiles.preview": lambda p: self.profiles.preview(need(p, "profile_id")),
            "profiles.apply": lambda p: self.profiles.apply(need(p, "profile_id")),
            "profiles.undo": lambda p: self.profiles.undo(need(p, "batch")),
            "skills.get": self.skills_get,
            "skills.import": self.skills_import,
            **self.settled.handlers(self._free, lambda s: self.channel.event("skill.changed", {"skill_id": s})),
            "discover.search": lambda p: search_skills_sh(need(p, "query")),
            "skills.remove": self.skills_remove,
            "usage.scan": self.usage_scan,
            "tokens.scan": self.tokens_scan,
            "tokens.state": lambda p: self.tokens.state(),
            "tokens.badge": lambda p: self.tokens.badge(),
            "tokens.overview": lambda p: self.tokens.overview(_days(p)),
            "tokens.projects": lambda p: self.tokens.projects(_days(p)),
            "tokens.sessions": self.tokens_sessions,
            "tokens.session": lambda p: {**self.tokens.session(need(p, "session")),
                                         "judged": self.insights.judged(need(p, "session"))},
            "insights.reports": lambda p: self.insights.reports(),
            "insights.report": lambda p: self.insights.report(need(p, "file")),
            "insights.outcomes": lambda p: self.insights.outcomes(),
            **self.setup.handlers(), **self.grading.handlers(),
            "files.save_csv": lambda p: save_csv(need(p, "path"), need(p, "text")),
            "reorg.projects": lambda p: self.reorg.projects(),
            "reorg.check": lambda p: self.reorg.can(need(p, "skill_id")),
            "reorg.preview": lambda p: self.reorg.preview(need(p, "skill_id"), *self._change(p)),
            "reorg.apply": self.reorg_apply,
            "reorg.undo": self.reorg_undo,
            "packs.list": lambda p: self.packs.list(),
            "packs.remove": self.packs_remove,
            "packs.put_back": self.packs_put_back,
            **self.switches.handlers(),
            **self.servers.handlers(),
            **self.trials.handlers(),
            **self.review.handlers(),
            "usage.summary": lambda p: self.usage.summary(self._skill_rows()),
            "checks.start": self.checks_start,
            "checks.report": lambda p: self.checks.report(need(p, "check_id")),
            "marks.add": lambda p: self._mark(p, need(p, "reason").strip()),
            "marks.remove": lambda p: self._mark(p, None),
            "looks.overrule": self._overrule,
            "looks.mine": self._mine,
            "makers.list": lambda p: self.improver.list_makers(),
            "recipes.list": lambda p: self.recipes.list(),
            "recipes.save": lambda p: self.recipes.save(need(p, "text")),
            "recipes.delete": lambda p: self.recipes.delete(need(p, "id")),
            "recipes.templates": lambda p: self.recipes.templates(),
            "improve.start": self.improve_start,
            "make.create": self.make_create,
            "pipeline.start": self.pipeline_start,
            "installs.preview": lambda p: self.installs.preview(self._version_id(p)),
            "installs.apply": self.installs_apply,
            "installs.uninstall": self.installs_uninstall,
            "jobs.list": lambda p: self.jobs.list(),
            "jobs.cancel": lambda p: self.jobs.cancel(need(p, "job_id")),
            "versions.files": self.versions_files,
            "versions.read_file": self.versions_read_file,
            "versions.diff": self.versions_diff,
        }

    # ------------------------------------------------------------------ app & tools
    def app_info(self, _p: dict) -> dict:
        examples = Path(__file__).resolve().parents[2] / "examples" / "library"
        return {"version": __version__, "home": str(self.home), "pid": os.getpid(),
                "examples": str(examples) if examples.is_dir() else ""}

    def _mark(self, p: dict, reason: str | None) -> dict:
        refs = need(p, "findings", list)
        if reason is not None and len(reason) > MAX_REASON_CHARS:
            raise ApiError(f"Keep the reason under {MAX_REASON_CHARS} characters")
        return self._decide(p, lambda check_id, skill: self.checks.mark(check_id, refs, reason))

    def _overrule(self, p: dict) -> dict:
        refs, count = need(p, "findings", list), need(p, "count", bool)
        return self._decide(p, lambda check_id, skill: self.checks.overrule(check_id, refs, count))

    def _mine(self, p: dict) -> dict:
        """The owner says they made this skill, so the second look may clear false alarms on it."""
        def made(check_id: str, skill: dict) -> dict:
            self.provenance.set_by_hand(skill["origin_ref"], "made")
            self.checks.score_again(skill["id"])
            return self.checks.report(check_id)
        return self._decide(p, made)

    def _label_set(self, ref: str) -> None:
        """Who made a skill changed on the Skills page. A check that is running reads the new label by itself."""
        row = self.store.one("SELECT id FROM skills WHERE origin_ref = ?", ref)
        if row and not self.jobs.busy(row["id"]):
            self.checks.score_again(row["id"])
            self.channel.event("skill.changed", {"skill_id": row["id"]})

    def _decide(self, p: dict, decide: Callable[[str, dict], dict]) -> dict:
        check_id = need(p, "check_id")
        skill_id = self.workspace.version(self.checks.get(check_id)["version_id"])["skill_id"]
        self._free(skill_id)
        out = decide(check_id, self.workspace.skill(skill_id))
        self.channel.event("skill.changed", {"skill_id": skill_id})
        return out

    def tools_list(self, _p: dict) -> list[dict]:
        s = self.settings.all()
        ctx = Context(out_dir=self.home, llm=s["llm"], live=s["live"], upload=s["upload"],
                      llm_model=self.settings.model("checks"),
                      anthropic_key=anthropic_key() if s["llm"] or s["live"] else "",
                      openrouter_key=openrouter_key() if s["llm"] or s["live"] else "")
        rows = []
        builtin = {cls.id for cls in ALL_ADAPTERS}
        adapters = [cls() for cls in ALL_ADAPTERS] + [a for a in recipe_adapters(self.recipes.folder)
                                                      if a.id not in builtin]
        for a in adapters:
            info = a.info(ctx)
            ok, why = a.available(ctx)
            info["ready"] = ok
            info["why_not"] = why
            info["state"] = "ready" if ok else ("missing" if not info["installed"] else "off" if a.opt_in else "needs setup")
            info["skipped_by_user"] = a.id in s["skip"]
            info["source"] = "adapter" if a.id in builtin else "recipe"
            info["installable"] = installable(a.id)
            rows.append(info)
        return rows

    def tools_install(self, p: dict) -> dict:
        tool_id = need(p, "tool_id")
        if not installable(tool_id):
            raise ApiError(f"{tool_id} can't be installed from the app")
        return self.jobs.start("install-tool", f"Install {tool_id}", tool_id,
                               lambda job: install_tool(job, tool_id)).view()

    def tokens_sessions(self, p: dict) -> dict:
        """Every session, each with how /insights judged it ('' when it did not)."""
        found = self.tokens.sessions(_days(p), _optional_text(p, "project"))["sessions"]
        judged = self.insights.sessions()["judged"]
        return {"sessions": [{**s, "outcome": judged.get(s["session"], {}).get("outcome", "")} for s in found]}

    # ------------------------------------------------------------------ skills
    def _free(self, skill_id: str) -> None:
        """Refuse to start anything on a skill another job holds (they would fight over its stage and versions)."""
        if self.jobs.busy(skill_id):
            raise ApiError("Another job is working on this skill. Wait for it to finish, or cancel it.")

    def _latest_check(self, skill_id: str) -> dict | None:
        latest = self.workspace.newest(skill_id)
        return self.checks.latest_for_version(latest["id"]) if latest else None

    def _summary(self, skill: dict, snap=None, checks_key: str | None = None) -> dict:
        latest = self.workspace.newest(skill["id"])
        check = self.checks.latest_for_version(latest["id"]) if latest else None
        pipeline = self.store.one("SELECT * FROM pipelines WHERE skill_id = ? ORDER BY started_at DESC LIMIT 1",
                                  skill["id"])
        snap = snap or self.switches.snapshot()
        return {**skill, "latest_version": latest, "latest_check": check, "latest_pipeline": pipeline,
                "improve": self.settled.state(skill["id"], checks_key),
                "switch": self.switches.info(skill, snap), "returned": self.reorg.returned(skill)}

    def _skill_rows(self) -> list[dict]:
        return self.store.all("SELECT * FROM skills ORDER BY updated_at DESC")

    def skills_list(self, _p: dict) -> list[dict]:
        rows = self._skill_rows()
        snap = self.switches.snapshot()
        usage, checks_key = self.usage.by_skill(rows), self.settled.checks_key()
        return [{**self._summary(s, snap, checks_key), "usage": usage.get(s["id"])} for s in rows]

    def skills_get(self, p: dict) -> dict:
        skill = self.workspace.skill(need(p, "skill_id"))
        versions = self.store.all("SELECT * FROM versions WHERE skill_id = ? ORDER BY number DESC", skill["id"])
        for v in versions:
            v["checks"] = self.checks.for_version(v["id"])
        installs = self.store.all("SELECT * FROM installs WHERE skill_id = ? ORDER BY installed_at DESC", skill["id"])
        rows = self._skill_rows()
        snap = self.switches.snapshot()
        usage = self.usage.by_skill(rows).get(skill["id"])
        return {**self._summary(skill, snap), "usage": usage, "changes": self.reorg.for_skill(skill["id"]),
                "switch_changes": self.switches.changes(skill), "same_name": self.switches.same_name(skill, rows, snap),
                "versions": versions, "installs": installs,
                "makes": self.improver.for_skill(skill["id"]), "pipelines": self.pipelines.for_skill(skill["id"])}

    def skills_import(self, p: dict) -> dict:
        source = need(p, "source").strip()
        refresh = bool(p.get("refresh", False))
        names = p.get("names") or None
        if names is not None and (not isinstance(names, list) or not all(isinstance(n, str) for n in names)):
            raise ApiError("names must be a list of skill names")

        def work(job):
            job.step(f"Looking for skills in {source}")
            skipped: list[dict] = []

            def skip(name: str, reason: str) -> None:
                skipped.append({"name": name, "reason": reason})
                job.step(f"Skipped {name}: {reason}")

            rows = self.workspace.import_source(source, refresh=refresh, names=names,
                                                claim=lambda keys: self.jobs.claim_more(job, keys), on_skip=skip)
            names_skipped = ", ".join(s["name"] for s in skipped[:5]) + ("…" if len(skipped) > 5 else "")
            job.step(f"Imported {len(rows)} skill(s)"
                     + (f"; skipped {len(skipped)} ({names_skipped}): see the activity log" if skipped else ""))
            for row in rows:
                job.emit("skill.changed", {"skill_id": row["id"]})
            return {"skill_ids": [r["id"] for r in rows], "skipped": skipped}

        return self.jobs.start("import", f"Import {source}", source, work).view()

    def skills_remove(self, p: dict) -> dict:
        self._free(need(p, "skill_id"))
        if self.installs.holds_a_way_back(p["skill_id"]):
            raise ApiError("This skill is installed, or an install of it can still be restored. Uninstall it "
                           "first, so the folder it replaced is put back.")
        self.workspace.remove(p["skill_id"])
        return {"removed": p["skill_id"]}

    def usage_scan(self, _p: dict) -> dict:
        """Read the session logs for new skill runs; a scan already under way is joined, not doubled."""
        running = [j for j in self.jobs.list() if j["kind"] == "usage-scan" and j["status"] == "running"]
        if running:
            return running[0]
        return self.jobs.start("usage-scan", "Read skill usage from Claude Code's logs", "usage",
                               self._read_usage).view()

    def _after_pages(self, job) -> None:
        """Reading the logs slows every page down, so the pages already asked for go first."""
        if self.pages.busy():
            job.step("Waiting for the page to load")
            self.pages.wait(job.cancelled)

    def _read_usage(self, job) -> dict:
        self._after_pages(job)
        return self.usage.scan(job)

    def tokens_scan(self, _p: dict) -> dict:
        """Read the session logs for new replies' tokens; a read already under way is joined, not doubled."""
        running = [j for j in self.jobs.list() if j["kind"] == "token-scan" and j["status"] == "running"]
        if running:
            return running[0]
        return self.jobs.start("token-scan", "Read token use from Claude Code's logs", "tokens",
                               self._read_logs).view()

    def _read_logs(self, job) -> dict:
        """One read of the session logs: tokens first, then the waste signals the Your setup page shows. Once they
        are read whole, hooks whose text or findings changed are explained (when that setting is on)."""
        self._after_pages(job)
        tokens = self.tokens.scan(job)
        self._after_pages(job)
        read = {**tokens, "facts": self.facts.scan(job)}
        self._after_pages(job)
        self.hook_explainer.maybe_start()
        return read

    def _hooks_list(self) -> dict:
        listed = self.hooks.list()
        self.hook_explainer.maybe_start_soon()      # a hook added or edited since the last run
        return listed

    @staticmethod
    def _change(p: dict) -> tuple[str, str | None, str]:
        action, mode, project = need(p, "action"), p.get("mode") or "copy", p.get("project") or None
        if action not in ACTIONS or mode not in MODES or (project is not None and not isinstance(project, str)):
            raise ApiError("Invalid change: action must be move or aside, mode copy or link")
        return action, project, mode

    def reorg_apply(self, p: dict) -> dict:
        skill = self.workspace.skill(need(p, "skill_id"))
        action, project, mode = self._change(p)
        self._free(skill["id"])
        title = (f"Set the global {skill['name']} aside" if action == "aside"
                 else f"Move {skill['name']} into {Path(project or '').name} ({mode})")

        def work(job):
            change = self.reorg.apply(job, skill["id"], action, project, mode)
            self._changed_by_name(job, skill["name"])
            return change

        return self.jobs.start("reorg", title, skill["id"], work, claims=[skill["id"]]).view()

    def reorg_undo(self, p: dict) -> dict:
        change = self.store.one("SELECT * FROM reorg_changes WHERE id = ?", need(p, "change_id"))
        if not change:
            raise ApiError("There is no such change to undo.")
        skill = self.workspace.skill(change["skill_id"])
        self._free(skill["id"])

        def work(job):
            undone = self.reorg.undo(job, change["id"])
            self._changed_by_name(job, skill["name"])
            return undone

        return self.jobs.start("reorg", f"Undo: {change['action']} {skill['name']}", skill["id"], work,
                               claims=[skill["id"]]).view()

    def _changed_by_name(self, job, name: str) -> None:
        """A move or set-aside changes which copy runs, so every skill with that name is shown again."""
        for r in self.store.all("SELECT id FROM skills WHERE name = ?", name):
            job.emit("skill.changed", {"skill_id": r["id"]})

    # ------------------------------------------------------------------ checks
    def checks_start(self, p: dict) -> dict:
        version_id = p.get("version_id")
        if not version_id:
            version_id = self.workspace.latest_version(need(p, "skill_id"))["id"]
        version = self.workspace.version(version_id)
        skill = self.workspace.skill(version["skill_id"])
        self._free(skill["id"])
        overrides = p.get("options") or {}
        if not isinstance(overrides, dict):
            raise ApiError("options must be an object")

        def work(job):
            row = self.checks.run(job, version_id, overrides)
            job.emit("skill.changed", {"skill_id": skill["id"]})
            return row

        return self.jobs.start("check", f"Check {skill['name']} v{version['number']}", skill["id"], work,
                               claims=[skill["id"]]).view()

    # ------------------------------------------------------------------ make, improve, workflow
    def improve_start(self, p: dict) -> dict:
        version_id = p.get("version_id") or self.workspace.latest_version(need(p, "skill_id"))["id"]
        self._free(self.workspace.version(version_id)["skill_id"])
        if p.get("again") is not True:
            self.settled.refuse(version_id)
        maker = self.improver.maker(p.get("maker") or None)
        return self._improve(version_id, maker, self.settings.model("make", p.get("model")), p.get("recheck", True))

    def _improve(self, version_id: str, maker: Maker, model: str, recheck: bool = True) -> dict:
        version = self.workspace.version(version_id)
        skill = self.workspace.skill(version["skill_id"])
        self._free(skill["id"])
        self.improver.improvable(version_id)          # refuse now, not inside the job

        def work(job):
            row = self.improver.improve_with(job, version_id, maker, model)
            if row.get("status") == "error":
                raise ApiError(row.get("error") or "The maker failed")
            if row.get("to_version_id") and recheck:
                self.checks.run(job, row["to_version_id"])
                job.emit("skill.changed", {"skill_id": skill["id"]})
            return row

        return self.jobs.start("improve", f"Improve {skill['name']} v{version['number']}", skill["id"], work,
                               claims=[skill["id"]]).view()

    def make_create(self, p: dict) -> dict:
        name = need(p, "name").strip().lower()
        description = need(p, "description")
        maker_id = p.get("maker") or None
        self.improver.maker(maker_id)
        model = self.settings.model("make", p.get("model"))
        learn_first = p.get("learn_first", False)
        if not isinstance(learn_first, bool):
            raise ApiError("learn_first must be true or false")
        self.improver.check_request(name, description)
        if learn_first:
            self.trials.check_draft()

        def work(job):
            tasks, evidence = self.trials.draft_misses(job, name, description) if learn_first else (None, None)
            row = self.improver.create(job, name, description, maker_id, model, evidence)
            if row.get("status") != "done":
                raise ApiError(row.get("error") or "The maker wrote nothing")
            if tasks is not None:
                self.trials.keep_tasks(row["skill_id"], tasks)
            if p.get("check", True) and row.get("to_version_id"):
                self.checks.run(job, row["to_version_id"])
                job.emit("skill.changed", {"skill_id": row["skill_id"]})
            return row

        return self.jobs.start("make", f"Make {name}", name, work).view()

    def pipeline_start(self, p: dict) -> dict:
        ids = p.get("skill_ids")
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
            raise ApiError("skill_ids must be a non-empty list")
        for skill_id in ids:
            self.workspace.skill(skill_id)
            self._free(skill_id)
        overrides = p.get("policy") or {}
        if not isinstance(overrides, dict):
            raise ApiError("policy must be an object")
        self.pipelines.policy(overrides)                # validate before starting
        names = self.workspace.skill(ids[0])["name"] if len(ids) == 1 else f"{len(ids)} skills"
        subject = ids[0] if len(ids) == 1 else "workflow"
        return self.jobs.start("pipeline", f"Run workflow on {names}", subject,
                               lambda job: self.pipelines.run_many(job, ids, overrides), claims=ids).view()

    # ------------------------------------------------------------------ install
    def _version_id(self, p: dict) -> str:
        return p.get("version_id") or self.workspace.latest_version(need(p, "skill_id"))["id"]

    def installs_apply(self, p: dict) -> dict:
        version_id = self._version_id(p)
        self._free(self.workspace.version(version_id)["skill_id"])
        row = self.installs.install(version_id, override=p.get("override") is True,
                                    existing=p.get("existing", "archive"))
        self.channel.event("skill.changed", {"skill_id": row["skill_id"]})
        return row

    def packs_remove(self, p: dict) -> dict:
        repo, names = p.get("repo"), p.get("names")
        self.packs.checked(repo, names)         # refuse at once, not inside the job
        return self.jobs.start("pack-remove", f"Remove skills from {repo}", f"pack:{repo}",
                               lambda job: self.packs.remove(job, repo, names)).view()

    def packs_put_back(self, p: dict) -> dict:
        change_id = need(p, "change_id")
        return self.jobs.start("pack-put-back", "Put back removed skills", f"pack-change:{change_id}",
                               lambda job: self.packs.put_back(job, change_id)).view()

    def installs_uninstall(self, p: dict) -> dict:
        install_id = need(p, "install_id")
        row = self.store.one("SELECT skill_id FROM installs WHERE id = ?", install_id)
        if row:
            self._free(row["skill_id"])
        result = self.installs.uninstall(install_id)
        row = self.store.one("SELECT skill_id FROM installs WHERE id = ?", install_id)
        if row:
            self.channel.event("skill.changed", {"skill_id": row["skill_id"]})
        return result

    # ------------------------------------------------------------------ files
    def _version_root(self, p: dict) -> Path:
        return self.workspace.version_dir(self.workspace.version(need(p, "version_id")))

    def versions_files(self, p: dict) -> list[dict]:
        root = self._version_root(p)
        return [{"path": f.relative_to(root).as_posix(), "size": f.stat().st_size}
                for f in sorted(root.rglob("*")) if f.is_file()]

    def versions_diff(self, p: dict) -> dict:
        """What changed from `base_id` (default: the version's parent) to `version_id`."""
        version = self.workspace.version(need(p, "version_id"))
        base_id = p.get("base_id") or version.get("parent_id")
        if not base_id:
            raise ApiError("This is the first version; there is nothing to compare it with")
        base = self.workspace.version(base_id)
        if base["skill_id"] != version["skill_id"]:
            raise ApiError("Those versions belong to different skills")
        d = diff_folders(self.workspace.version_dir(base), self.workspace.version_dir(version))
        return {"base_id": base["id"], "base_number": base["number"], "version_id": version["id"],
                "version_number": version["number"], **d}

    def versions_read_file(self, p: dict) -> dict:
        root = self._version_root(p).resolve()
        target = (root / need(p, "path")).resolve()
        if root not in target.parents or not target.is_file():
            raise ApiError("That file is not part of this version")
        data = target.read_bytes()[:MAX_FILE_BYTES]
        text = data.decode("utf-8", errors="replace")
        return {"path": p["path"], "text": text, "truncated": target.stat().st_size > MAX_FILE_BYTES,
                "binary": b"\0" in data[:4096]}
