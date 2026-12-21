"""Tools the skill names that this computer no longer has (see tool_names). Free and local, and never part of the
verdict: what tools exist depends on this computer and changes over time, not on whether the skill is safe."""
from __future__ import annotations

from pathlib import Path

from ..models import Finding, Skill, ToolRun
from ..tool_names import problems
from .base import Adapter, Context
from .builtin import read_text
from .efficiency import _instruction_files, _reach


class BuiltinTools(Adapter):
    id = "builtin-tools"
    display = "skillcheck tool names"
    kind = "quality"
    description = "Tools the skill tells Claude to use that your recent sessions didn't have."

    def available(self, ctx: Context) -> tuple[bool, str]:
        if ctx.known_tools is None:
            return False, ("Needs a whole read of the tool lists in your session logs, which the app does in the "
                           "background")
        if ctx.origin.get("via") == "claude_ai":
            return False, "Synced from claude.ai: written for many setups, and not yours to change"
        return super().available(ctx)

    def run(self, skill: Skill, ctx: Context) -> ToolRun:
        r = self.new_run()
        files = _instruction_files(skill)
        direct, via = _reach(skill.body, files)
        texts = {"SKILL.md": read_text(Path(skill.path) / "SKILL.md"),
                 **{f: files[f] for f in sorted(direct | via.keys())}}
        everywhere = ctx.origin.get("applies", "global") != "project"
        for p in problems(texts, ctx.known_tools, everywhere=everywhere):
            r.findings.append(Finding(tool=self.id, severity="low", title=p.title, category="structure",
                                      rule=p.rule, message=p.message, remediation=p.remediation, file=p.file,
                                      line=p.line, evidence=p.name))
        r.metrics = {"tools_flagged": len(r.findings)}
        r.verdict = "pass" if not r.findings else "worth a look"
        return r
