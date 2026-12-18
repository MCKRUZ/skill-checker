from __future__ import annotations

import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..models import Skill, ToolRun
from ..runner import which


@dataclass
class Context:
    out_dir: Path                     # where raw tool outputs are written
    llm: bool = False                 # allow LLM-backed analyzers (costs tokens / sends text to a model)
    live: bool = False                # allow sandboxed live runs (Docker + agent + API spend)
    upload: bool = False              # allow tools that send skill contents to a vendor API (Snyk)
    timeout: int = 300
    only: set[str] = field(default_factory=set)
    skip: set[str] = field(default_factory=set)
    library_skills: list[Skill] = field(default_factory=list)  # all skills in this run (for overlap checks)
    target_root: Path | None = None
    cancel: threading.Event = field(default_factory=threading.Event)  # set to stop a run early
    extra_adapters: list = field(default_factory=list)   # adapters from tool recipes, run beside the built-ins
    anthropic_key: str = ""   # for AI checkers' own launches only (see skillcheck.ai_keys)
    openrouter_key: str = ""  # the same, for embeddings through OpenRouter

    def cancelled(self) -> bool:
        return self.cancel.is_set()

    def raw_path(self, skill: Skill, tool: str, ext: str = "json") -> Path:
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", skill.rel or skill.name)[:80]
        d = self.out_dir / "raw" / safe
        d.mkdir(parents=True, exist_ok=True)
        return d / f"{tool}.{ext}"


class Adapter:
    id = "base"
    display = "Base"
    kind = "security"
    homepage = ""
    install = ""                 # how to install, shown in `skillcheck tools`
    bins: tuple[str, ...] = ()   # executables required (first found is used)
    env_any: tuple[str, ...] = ()  # at least one of these env vars must be set
    opt_in = ""                  # "" | "llm" | "live" | "upload"
    explicit_start = False       # heavy work (agent runs in Docker): runs only in a check that names it in `only`
    scope = "skill"              # "skill" (once per skill) | "library" (once per run)
    description = ""

    def binary(self) -> str | None:
        for b in self.bins:
            p = which(b)
            if p:
                return p
        return None

    def available(self, ctx: Context) -> tuple[bool, str]:
        if self.opt_in == "llm" and not ctx.llm:
            return False, "LLM analysis is off (add --llm)"
        if self.opt_in == "live" and not ctx.live:
            return False, "Live evaluation is off (add --live)"
        if self.opt_in == "upload" and not ctx.upload:
            return False, "Sends skill contents to a vendor API; off unless you add --allow-upload"
        if self.explicit_start and self.id not in ctx.only:
            return False, "Starts real agent runs in Docker; runs only when you start it from the skill page"
        if self.bins and not self.binary():
            return False, f"Not installed ({self.install or self.bins[0]})"
        if not self.env_ok(ctx):
            return False, f"Needs one of: {', '.join(self.env_any)}"
        return True, ""

    def env_ok(self, ctx: Context | None) -> bool:
        return not self.env_any or any(os.environ.get(e) for e in self.env_any)

    def new_run(self) -> ToolRun:
        return ToolRun(tool=self.id, display=self.display, kind=self.kind)

    def execute(self, skill: Skill, ctx: Context) -> ToolRun:
        if ctx.cancelled():
            r = self.new_run()
            r.status, r.reason = "skipped", "Cancelled"
            return r
        ok, why = self.available(ctx)
        if not ok:
            r = self.new_run()
            r.status, r.reason = "skipped", why
            return r
        start = time.time()
        try:
            r = self.run(skill, ctx)
        except Exception as e:  # noqa: BLE001 - one broken tool must never kill the whole report
            r = self.new_run()
            r.status, r.reason = "error", f"{type(e).__name__}: {e}"
        if not r.duration_s:
            r.duration_s = round(time.time() - start, 2)
        return r

    def run(self, skill: Skill, ctx: Context) -> ToolRun:  # pragma: no cover - abstract
        raise NotImplementedError

    def info(self, ctx: Context | None = None) -> dict:
        b = self.binary() if self.bins else None
        return {"id": self.id, "display": self.display, "kind": self.kind, "homepage": self.homepage,
                "install": self.install, "opt_in": self.opt_in, "explicit_start": self.explicit_start,
                "scope": self.scope,
                "installed": bool(b) if self.bins else True, "path": b or "",
                "env_ok": self.env_ok(ctx),
                "env_any": list(self.env_any), "description": self.description}
