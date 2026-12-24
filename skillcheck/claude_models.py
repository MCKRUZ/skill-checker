"""Which Claude model each of skillcheck's Claude actions uses, and what a choice costs.

Every action that runs Claude is listed in FEATURES, with the model it used before models could be chosen as its
default, so nothing changes until the owner picks another in Settings ("model_<key>"). An action started by a click
may name a model for that click alone; one that runs on its own always uses its setting. Prices come from
model_prices, so a model is offered only where its price is known."""
from __future__ import annotations

from dataclasses import dataclass

from .model_prices import price_of

FABLE, OPUS, SONNET, HAIKU = "claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"
CLI_DEFAULT = ""                     # the claude program's own default, offered only where a feature allows it
CHOICES: dict[str, str] = {FABLE: "Fable 5.2", OPUS: "Opus 5.5", SONNET: "Sonnet 5.5", HAIKU: "Haiku 5.5"}
CLICK, AUTO = "click", "auto"


class ModelError(ValueError):
    """A model that isn't offered for that action; the message says so in plain words."""


@dataclass(frozen=True)
class Feature:
    key: str
    label: str
    starts: str                      # CLICK: the owner starts it; AUTO: skillcheck starts it on its own
    default: str
    cli_default: bool = False        # whether "Claude Code's own default" is offered
    never: tuple[str, ...] = ()      # models it can't use, and why in `never_why`
    never_why: str = ""

    @property
    def setting(self) -> str:
        return f"model_{self.key}"

    def allows(self, model: str) -> bool:
        if model == CLI_DEFAULT:
            return self.cli_default
        return model in CHOICES and model not in self.never


FEATURES: tuple[Feature, ...] = (
    Feature("explain_hook", "Explain a hook", CLICK, OPUS),
    Feature("fix_hook", "Fix a hook with Claude", CLICK, OPUS),
    Feature("grade", "Grade past sessions", CLICK, OPUS),
    Feature("make", "Make or improve a skill", CLICK, CLI_DEFAULT, cli_default=True),
    Feature("write_tasks", "Write a skill's test tasks", CLICK, OPUS),
    # Claude Code's plugin eval tells its judge (Haiku) from the worker by model, so the worker can't be Haiku.
    Feature("test_skill", "Test a skill in the sealed box", CLICK, SONNET, never=(HAIKU,),
            never_why="the plugin eval's judge is Haiku, and it tells the judge from the worker by model"),
    Feature("mcp_summary", "Say what an MCP server does, after a test", CLICK, HAIKU),
    Feature("review", "Review instruction files", CLICK, OPUS),
    Feature("review_check", "Check a review of instruction files", CLICK, FABLE),
    Feature("explain_hooks_auto", "Explain hooks on its own", AUTO, OPUS),
    Feature("second_look", "Second look at security warnings", AUTO, OPUS),
    Feature("improve_auto", "Improve skills a check says need it", AUTO, CLI_DEFAULT, cli_default=True),
    Feature("checks", "Claude checks while checking a skill", AUTO, HAIKU),
)
BY_KEY: dict[str, Feature] = {f.key: f for f in FEATURES}


def feature(key: str) -> Feature:
    return BY_KEY[key]


def label(model: str) -> str:
    return CHOICES.get(model) or ("Claude Code's default" if model == CLI_DEFAULT else model)


def check(key: str, model: object) -> str:
    """The model, if that action may use it; ModelError otherwise."""
    f = BY_KEY[key]
    if not isinstance(model, str) or not f.allows(model):
        why = f" ({f.never_why})" if isinstance(model, str) and model in f.never else ""
        raise ModelError(f"{f.label} can't use {label(model) if isinstance(model, str) else model!r}{why}")
    return model


def model_for(settings, key: str, chosen: object = None) -> str:
    """The model an action runs with: the one chosen for this click (None: none chosen; "" is Claude Code's own
    default, where offered), else the owner's setting for it. An action that runs on its own never takes one."""
    f = BY_KEY[key]
    if chosen is not None:
        if f.starts == AUTO:
            raise ModelError(f"{f.label} runs on its own, so its model is set in Settings")
        return check(key, chosen)
    return settings.get(f.setting)


def estimate_usd(model: str, in_chars: int, out_tokens: int) -> float | None:
    """Dollars at API prices for a prompt of `in_chars` characters and an answer of `out_tokens` tokens; None for
    Claude Code's own default, whose model isn't known here."""
    price = price_of(model) if model else None
    if price is None:
        return None
    return (in_chars / 4 * price.input + out_tokens * price.output) / 1_000_000


def view() -> dict:
    """What the screens need: the models with their prices, and every action with its allowed models."""
    def priced(m: str) -> dict:
        p = price_of(m)
        return {"id": m, "label": CHOICES[m], "input_usd": p.input if p else None, "output_usd": p.output if p else None}

    return {"models": [priced(m) for m in CHOICES],
            "features": [{"key": f.key, "label": f.label, "starts": f.starts, "default": f.default,
                          "setting": f.setting,
                          "allowed": ([CLI_DEFAULT] if f.cli_default else []) + [m for m in CHOICES if f.allows(m)],
                          "never": list(f.never), "never_why": f.never_why} for f in FEATURES]}
