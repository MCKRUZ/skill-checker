"""User settings for the app, with defaults and validation (the UI sends whatever the user typed)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import claude_models
from .protocol import ApiError
from .store import Store

DEFAULTS: dict[str, Any] = {
    "llm": False,                 # LLM-backed analyzers, trigger test, MCP server summaries (sends text to a model)
    "live": False,                # custom tools that run the skill with an agent
    "second_look_auto": True,     # clear a serious warning Claude proves a false alarm, on skills surely yours
    "upload": False,              # tools that send skill contents to a vendor API (custom tools)
    "workers": 4,                 # checkers run in parallel
    "timeout": 300,               # per-tool timeout, seconds
    "skip": [],                   # tool ids never to run
    "install_root": str(Path.home() / ".claude" / "skills"),
    "auto_improve": True,         # pipeline: improve skills whose verdict is REVIEW
    "auto_install": False,        # pipeline: install skills that PASS into install_root
    "max_improve_attempts": 2,
    "maker": "claude-improver",   # default maker for Make & improve
    "maker_timeout": 900,         # seconds a maker may run
    "maker_budget_usd": 1.0,      # spending cap per maker run (claude --max-budget-usd)
    "box_limit_usd": 2.0,         # spending cap per waza or SkillOpt run
    "matched_tasks": False,       # write test tasks as matched variants, one part of the skill per learn/gate/exam trio
    "github_names": [],           # your GitHub accounts, for "made by you"; empty = git's user.name
    "setup_off": [],              # Your setup page items not to show
    "grading": False,             # grade past sessions with Claude when asked (sends a short summary to Anthropic)
    "grading_limit_usd": 1.0,     # spending cap per grading run
    "hook_explain_auto": True,    # explain each hook with Claude once, and when it changes (sends it to Anthropic)
    "hook_explain_limit_usd": 10.0,  # spending cap per day for explaining hooks on its own
    "five_hour_budget_usd": 0.0,  # a spend budget for each 5-hour window, at API prices; 0 = none
    "retired_tools": [],          # names of tools and servers you no longer have, looked for in skills
    "review_limit_usd": 10.0,     # spending cap per review of instruction files, all its Claude runs together
    # The model each Claude action uses (claude_models.FEATURES); each starts at the one it used before.
    **{f.setting: f.default for f in claude_models.FEATURES},
}
MODELS = {f.setting: f.key for f in claude_models.FEATURES}

BOOLS = {"llm", "live", "upload", "second_look_auto", "auto_improve", "auto_install", "grading", "hook_explain_auto",
         "matched_tasks"}
INTS = {"workers": (1, 16), "timeout": (30, 3600), "max_improve_attempts": (0, 5), "maker_timeout": (60, 7200)}
FLOATS = {"maker_budget_usd": (0.05, 25.0), "box_limit_usd": (0.5, 25.0), "grading_limit_usd": (0.25, 25.0),
          "hook_explain_limit_usd": (0.25, 25.0), "review_limit_usd": (0.5, 50.0),
          "five_hour_budget_usd": (0.0, 10_000.0)}


class Settings:
    def __init__(self, store: Store) -> None:
        self.store = store

    def all(self) -> dict:
        return {k: self.store.get_setting(k, v) for k, v in DEFAULTS.items()}

    def get(self, key: str) -> Any:
        return self.store.get_setting(key, DEFAULTS[key])

    def model(self, feature: str, chosen: object = None) -> str:
        """The model a Claude action runs with (claude_models.model_for): the one a click chose, else its setting."""
        try:
            return claude_models.model_for(self, feature, chosen)
        except claude_models.ModelError as e:
            raise ApiError(str(e)) from e

    def models(self) -> dict:
        """What the screens need to offer a model for each action, with the one each starts at."""
        view = claude_models.view()
        return {**view, "features": [{**f, "current": self.get(f["setting"])} for f in view["features"]]}

    def update(self, changes: dict) -> dict:
        valid = {key: self._validate(key, value) for key, value in changes.items()}  # all or nothing
        for key, value in valid.items():
            self.store.set_setting(key, value)
        return self.all()

    @staticmethod
    def _validate(key: str, value: Any) -> Any:
        if key not in DEFAULTS:
            raise ApiError(f"Unknown setting: {key}")
        if key in BOOLS:
            if not isinstance(value, bool):
                raise ApiError(f"{key} must be true or false")
            return value
        if key in INTS:
            lo, hi = INTS[key]
            if not isinstance(value, int) or isinstance(value, bool) or not lo <= value <= hi:
                raise ApiError(f"{key} must be a whole number from {lo} to {hi}")
            return value
        if key in FLOATS:
            lo, hi = FLOATS[key]
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not lo <= value <= hi:
                raise ApiError(f"{key} must be a number from {lo} to {hi}")
            return float(value)
        if key in MODELS:
            try:
                return claude_models.check(MODELS[key], value)
            except claude_models.ModelError as e:
                raise ApiError(str(e)) from e
        if key == "skip":
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ApiError("skip must be a list of tool ids")
            return value
        if key == "setup_off":
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ApiError("setup_off must be a list of item ids")
            return sorted({v for v in value if v})[:50]
        if key == "retired_tools":
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ApiError("retired_tools must be a list of names")
            kept: dict[str, str] = {}
            for v in (v.strip() for v in value):
                if v and len(v) <= 80:
                    kept.setdefault(v.lower(), v)      # one copy of each name, however it is capitalised
            return list(kept.values())[:50]
        if key == "github_names":
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ApiError("github_names must be a list of GitHub account names")
            return [v.strip() for v in value if v.strip()][:10]
        if not isinstance(value, str):
            raise ApiError(f"{key} must be text")
        if key == "install_root":
            if not value.strip():
                raise ApiError("install_root can't be empty")
            return str(Path(value).expanduser())
        return value.strip()

    def check_options(self, overrides: dict) -> dict:
        s = self.all()
        opts = {"llm": s["llm"], "live": s["live"], "upload": s["upload"], "workers": s["workers"],
                "timeout": s["timeout"], "skip": list(s["skip"]), "only": [], "llm_model": self.model("checks")}
        for key in ("llm", "live", "upload"):
            if key in overrides:
                opts[key] = self._validate(key, overrides[key])
        if "only" in overrides:
            if not isinstance(overrides["only"], list):
                raise ApiError("only must be a list of tool ids")
            opts["only"] = [str(x) for x in overrides["only"]]
        return opts
