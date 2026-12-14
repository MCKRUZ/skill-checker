"""Skill makers: programs that write or improve a skill folder in place.

A maker gets a working folder (a disposable copy of a skill version, or an empty folder for a new skill) and a
brief on stdin, edits the folder, and reports what it did. The engine decides what happens next: a changed folder
becomes a new version and is re-checked; nothing a maker writes is installed without passing a check.

The built-in maker drives the Claude Code CLI headlessly, limited to file tools inside the working folder.
"""
from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..runner import stream, which

Progress = Callable[[str], None]


@dataclass
class MakeRequest:
    workdir: Path
    brief: str
    mode: str                          # improve | create
    timeout: int = 900
    model: str = ""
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

    def command(self, req: MakeRequest) -> list[str]:
        exe = which("claude") or "claude"
        cmd = [exe, "-p", "--output-format", "stream-json", "--verbose",
               "--setting-sources", "project",              # not the user's hooks, plugins or CLAUDE.md
               "--tools", ",".join(FILE_TOOLS),
               "--permission-mode", "dontAsk",             # anything not allowed below is refused, never asked
               "--allowedTools", "Read(./**)", "Edit(./**)", "Write(./**)", "Glob", "Grep",
               "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
               "--no-session-persistence",
               "--max-budget-usd", f"{req.budget_usd:.2f}"]
        if req.model:
            cmd += ["--model", req.model]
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

        res = stream(self.command(req), input_text=req.brief, timeout=req.timeout, cwd=str(req.workdir),
                     env=_child_env(), cancel=req.cancel, on_line=on_line)
        cost = final.get("total_cost_usd")
        if res.cancelled:
            return MakeResult(False, error="Cancelled", cost_usd=cost, log=log)
        if res.timed_out:
            return MakeResult(False, error=f"Timed out after {req.timeout}s", cost_usd=cost, log=log)
        if not final:
            return MakeResult(False, error=(res.stderr.strip() or f"claude exited with code {res.rc}")[-600:],
                              log=log)
        summary = str(final.get("result") or "").strip()
        if final.get("is_error") or final.get("subtype") != "success":
            return MakeResult(False, summary=summary, error=summary or str(final.get("subtype")), cost_usd=cost,
                              log=log)
        return MakeResult(True, summary=summary, cost_usd=cost, log=log)


BUILTIN_MAKERS: list[Maker] = [ClaudeMaker()]
