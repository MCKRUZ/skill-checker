"""Skill makers: programs that write or improve a skill folder in place.

A maker gets a working folder (a disposable copy of a skill version, or an empty folder for a new skill) and a
brief on stdin, edits the folder, and reports what it did. The engine decides what happens next: a changed folder
becomes a new version and is re-checked; nothing a maker writes is installed without passing a check.

The built-in maker drives the Claude Code CLI headlessly, limited to file tools inside the working folder.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..claude_cli import locked_args, without_warnings
from ..recipes import Recipe, fill, load_recipes
from ..runner import stream, which

Progress = Callable[[str], None]


@dataclass
class MakeRequest:
    workdir: Path
    brief: str
    mode: str                          # improve | create
    model: str                         # "" is the claude program's own default
    timeout: int = 900
    budget_usd: float = 1.0
    cancel: threading.Event = field(default_factory=threading.Event)
    progress: Progress = lambda text: None


@dataclass
class MakeResult:
    ok: bool
    summary: str = ""
    error: str = ""
    cost_usd: float | None = None
    log: list[str] = field(default_factory=list)
    untested: bool = False          # part of the rewrite was undone only because it could not be tested


class Maker:
    id = ""
    display = ""
    description = ""
    source = "built-in"

    def available(self) -> tuple[bool, str]:
        raise NotImplementedError

    def make(self, req: MakeRequest) -> MakeResult:
        raise NotImplementedError

    def info(self) -> dict:
        ok, why = self.available()
        return {"id": self.id, "display": self.display, "description": self.description, "source": self.source,
                "ready": ok, "why_not": why}


# A nested `claude` started from inside a Claude Code session would otherwise think it is part of that session.
_PARENT_SESSION_VARS = ("CLAUDECODE",)
_PARENT_SESSION_PREFIX = "CLAUDE_CODE_"
FILE_TOOLS = ["Read", "Edit", "Write", "Glob", "Grep"]
# Agent configuration a skill could ship to take over the agent that edits it: hooks and env in .claude/settings,
# MCP servers, and instruction files. The improver moves these out of the working copy before any maker runs.
AGENT_CONFIG_DIRS = (".claude", ".gemini", ".codex", ".cursor")
AGENT_CONFIG_FILES = (".mcp.json", "CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "GEMINI.md")
AGENT_CONFIG = AGENT_CONFIG_DIRS + AGENT_CONFIG_FILES


def _child_env() -> dict:
    drop = [k for k in os.environ if k in _PARENT_SESSION_VARS or k.startswith(_PARENT_SESSION_PREFIX)]
    return {k: None for k in drop}


def _describe_tool(tool: dict) -> str:
    name = tool.get("name", "?")
    args = tool.get("input") or {}
    target = args.get("file_path") or args.get("path") or args.get("pattern") or ""
    return f"{name} {Path(str(target)).name}".strip() if target else name


class ClaudeMaker(Maker):
    id = "claude-improver"
    display = "Claude (Claude Code CLI)"
    description = ("Improves a skill against its check findings, or writes a new skill from a description, using "
                   "the claude CLI limited to file tools inside a scratch copy.")

    def available(self) -> tuple[bool, str]:
        return (True, "") if which("claude") else (False, "The claude CLI is not on PATH")

    def command(self, req: MakeRequest, config_dir: Path) -> list[str]:
        """The claude command line; its config files are written to `config_dir`, outside the working folder."""
        exe = which("claude") or "claude"
        cmd = [exe, "-p", "--output-format", "stream-json", "--verbose", *locked_args(config_dir),
               "--tools", ",".join(FILE_TOOLS),
               "--permission-mode", "dontAsk",             # anything not allowed below is refused, never asked
               "--no-session-persistence",
               "--max-budget-usd", f"{req.budget_usd:.2f}"]
        if req.model:
            cmd += ["--model", req.model]
        # Path-scoped rules only: a bare "Glob" or "Grep" rule would allow searching anywhere on the machine.
        # Searches inside the working folder need no rule. The variadic flags come last.
        cmd += ["--allowedTools", "Read(./**)", "Edit(./**)", "Write(./**)"]
        targets = [f"./{d}/**" for d in AGENT_CONFIG_DIRS] + [f"./{f}" for f in AGENT_CONFIG_FILES]
        cmd += ["--disallowedTools"] + [f"{tool}({t})" for t in targets for tool in ("Edit", "Write")]
        return cmd

    def make(self, req: MakeRequest) -> MakeResult:
        log: list[str] = []
        final: dict = {}

        def on_line(line: str) -> None:
            nonlocal final
            try:
                event = json.loads(line)
            except ValueError:
                return
            kind = event.get("type")
            if kind == "assistant":
                for part in event.get("message", {}).get("content", []):
                    if part.get("type") == "tool_use":
                        text = _describe_tool(part)
                        log.append(text)
                        req.progress(text)
            elif kind == "result":
                final = event

        with tempfile.TemporaryDirectory(prefix="skillcheck-claude-", ignore_cleanup_errors=True) as config_dir:
            res = stream(self.command(req, Path(config_dir)), input_text=req.brief, timeout=req.timeout,
                         cwd=str(req.workdir), env=_child_env(), cancel=req.cancel, on_line=on_line)
        cost = final.get("total_cost_usd")
        if res.cancelled:
            return MakeResult(False, error="Cancelled", cost_usd=cost, log=log)
        if res.timed_out:
            return MakeResult(False, error=f"Timed out after {req.timeout}s", cost_usd=cost, log=log)
        if not final:
            why = without_warnings(res.stderr).strip() or f"claude exited with code {res.rc}"
            return MakeResult(False, error=why[-600:], log=log)
        summary = str(final.get("result") or "").strip()
        if final.get("is_error") or final.get("subtype") != "success":
            return MakeResult(False, summary=summary, error=summary or str(final.get("subtype")), cost_usd=cost,
                              log=log)
        return MakeResult(True, summary=summary, cost_usd=cost, log=log)


class RecipeMaker(Maker):
    """A maker defined by a tool recipe: runs in the working folder with the brief on stdin; exit code 0 means
    it finished, and whatever it printed last is its summary."""
    source = "recipe"

    def __init__(self, recipe: Recipe) -> None:
        self.recipe = recipe
        self.id = recipe.id
        self.display = recipe.name
        self.description = recipe.description

    def available(self) -> tuple[bool, str]:
        missing = [b for b in (self.recipe.requires or self.recipe.command[:1]) if not which(b)]
        return (False, f"Not installed: {', '.join(missing)}") if missing else (True, "")

    def make(self, req: MakeRequest) -> MakeResult:
        cmd = fill(self.recipe.command, {"workdir": str(req.workdir)})
        cmd[0] = which(cmd[0]) or cmd[0]
        lines: list[str] = []

        def on_line(line: str) -> None:
            if line.strip():
                lines.append(line)
                req.progress(line.strip()[:160])

        res = stream(cmd, input_text=req.brief, timeout=self.recipe.timeout or req.timeout, cwd=str(req.workdir),
                     cancel=req.cancel, on_line=on_line)
        if res.cancelled:
            return MakeResult(False, error="Cancelled", log=lines)
        if res.timed_out or res.rc != 0:
            why = f"Timed out after {self.recipe.timeout or req.timeout}s" if res.timed_out else \
                f"Exited with code {res.rc}: {(without_warnings(res.stderr).strip() or res.stdout.strip())[-400:]}"
            return MakeResult(False, error=why, log=lines)
        return MakeResult(True, summary="\n".join(lines[-8:])[-2000:], log=lines)


BUILTIN_MAKERS: list[Maker] = [ClaudeMaker()]


def all_makers(recipe_dir: Path) -> list[Maker]:
    """The built-in makers plus every maker recipe, read fresh so a new recipe works without a restart."""
    builtin = {m.id for m in BUILTIN_MAKERS}
    recipes = [RecipeMaker(r) for r in load_recipes(recipe_dir)[0] if r.role == "maker" and r.id not in builtin]
    return [*BUILTIN_MAKERS, *recipes]
