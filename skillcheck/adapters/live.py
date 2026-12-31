"""Live evaluation: asks a model, so it is opt-in (--live) and costs tokens.

* Trigger routing test   - skillcheck's own isolated check of whether the right skill gets picked
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import urllib.request
from pathlib import Path

from ..models import Finding, Skill, ToolRun
from ..claude_cli import locked_args
from ..runner import short_err, stream, which
from ..skill_listing import hidden, listed_text
from .base import Adapter, Context

# ---------------------------------------------------------------- trigger routing test
GENERIC_DISTRACTORS = [
    ("pdf", "Read, extract, merge, split or fill PDF files. Use when a PDF is involved."),
    ("docx", "Create or edit Word documents. Use when the user wants a .docx file."),
    ("xlsx", "Create, edit or analyze spreadsheets. Use when a spreadsheet is the input or output."),
    ("code-review", "Review a diff or pull request for bugs and style issues. Use when asked to review code."),
    ("web-research", "Search the web and summarise sources. Use when current information is needed."),
    ("frontend-design", "Design and build web UI with good typography and layout. Use for UI work."),
]


class LLM:
    """Tiny model client: Anthropic API if a key is set, otherwise the local `claude` CLI (your Claude Code login)."""

    def __init__(self, model: str) -> None:
        self.key = os.environ.get("ANTHROPIC_API_KEY")
        self.model = model                  # a full model id: the API needs one, and the CLI takes it too
        self.cli = which("claude")
        self.calls = 0

    @property
    def ok(self) -> bool:
        return bool(self.key or self.cli)

    def ask(self, prompt: str, max_tokens: int = 800) -> str:
        self.calls += 1
        if self.key:
            body = json.dumps({"model": self.model, "max_tokens": max_tokens,
                               "messages": [{"role": "user", "content": prompt}]}).encode()
            req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, method="POST",
                                         headers={"x-api-key": self.key, "anthropic-version": "2023-06-01",
                                                  "content-type": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.load(resp)
            return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        # The prompt carries skill text, which is untrusted: no tools, no settings (so no hooks or plugins) and
        # no MCP servers, so the CLI can only answer in text. It goes on stdin, never on the command line.
        # It runs in an empty folder, because Claude is told about the folder it starts in and that changes its picks.
        env = {k: None for k in os.environ if k == "CLAUDECODE" or k.startswith("CLAUDE_CODE_")}
        with tempfile.TemporaryDirectory(prefix="skillcheck-claude-", ignore_cleanup_errors=True) as config_dir:
            cmd = [self.cli, "-p", "--output-format", "text",
                   "--model", self.model,
                   *locked_args(Path(config_dir)), "--no-session-persistence", "--tools", ""]
            res = stream(cmd, input_text=prompt, timeout=300, env=env, cwd=config_dir)
        if res.rc != 0:
            raise RuntimeError(short_err(res))
        return res.stdout


def _json_from(text: str) -> object:
    m = re.search(r"\{.*\}|\[.*\]", text, re.S)
    return json.loads(m.group(0)) if m else None


def catalog_of(skills: list[Skill]) -> str:
    """The list of skills Claude chooses from: these, and some everyday ones when they are few."""
    catalog = [(s.name, listed_text(s.frontmatter)[:600]) for s in skills]
    names = {n for n, _ in catalog}
    if len(catalog) < 4:
        catalog += [d for d in GENERIC_DISTRACTORS if d[0] not in names]
    return "\n".join(f"- {n}: {d}" for n, d in catalog)


def pick(llm: LLM, catalog: str, request: str) -> str:
    """The skill the model would load for a request, or "none"."""
    ans = _json_from(llm.ask(
        "You are an agent choosing which skill to load. Available skills:\n"
        f"{catalog}\n\nUser request: {request}\n\n"
        'Reply with JSON only: {"skill": "<exact skill name or none>"}', max_tokens=60)) or {}
    return str(ans.get("skill", "none")).strip()


class TriggerTest(Adapter):
    id = "trigger-test"
    display = "Trigger routing test"
    kind = "live"
    opt_in = "llm"
    scope = "library"
    description = ("Generates realistic requests for each skill, then asks a model which skill it would load from the "
                   "full catalog. Finds skills that under-trigger, over-trigger, or get stolen by a sibling.")

    def available(self, ctx: Context) -> tuple[bool, str]:
        ok, why = super().available(ctx)
        if ok and not LLM(ctx.llm_model).ok:
            return False, "Needs ANTHROPIC_API_KEY or the claude CLI"
        return ok, why

    @staticmethod
    def _write_requests(llm: LLM, s: Skill) -> list[tuple[str, bool]]:
        """New requests for a skill, each with whether the skill should be picked for it."""
        gen = _json_from(llm.ask(
            "You write test prompts for an AI agent skill.\n"
            f"Skill name: {s.name}\nSkill description: {s.frontmatter.get('description', '')}\n"
            f"Skill instructions (excerpt):\n{s.body[:1500]}\n\n"
            "Write 3 realistic, varied user requests that SHOULD use this skill (do not reuse words from the "
            "name), and 2 near-miss requests on a related topic that should NOT use it.\n"
            'Reply with JSON only: {"should": ["..."], "should_not": ["..."]}'))
        return ([(p, True) for p in list(gen.get("should", []))[:3]]
                + [(p, False) for p in list(gen.get("should_not", []))[:2]])

    def run_library(self, skills: list[Skill], ctx: Context) -> tuple[dict[str, ToolRun], dict]:
        llm = LLM(ctx.llm_model)
        cap = int(os.environ.get("SKILLCHECK_TRIGGER_MAX_SKILLS", "25"))
        catalog = catalog_of(skills)
        runs: dict[str, ToolRun] = {}
        matrix: dict[str, dict[str, int]] = {}
        for s in skills[:cap]:
            r = self.new_run()
            if hidden(s.frontmatter):       # Claude never sees its description, so there is nothing to pick from
                r.status, r.reason = "skipped", "Only you can start this skill, so Claude never picks it"
                runs[s.rel or s.name] = r
                continue
            try:
                requests = ctx.routing_requests or self._write_requests(llm, s)
                should = [p for p, expect in requests if expect]
                should_not = [p for p, expect in requests if not expect]
                picks = [(prompt, pick(llm, catalog, prompt), expect) for prompt, expect in requests]
            except Exception as e:  # noqa: BLE001
                r.status, r.reason = "error", f"{type(e).__name__}: {e}"
                runs[s.rel or s.name] = r
                continue
            hits = sum(1 for _, p, e in picks if e and p == s.name)
            false_hits = sum(1 for _, p, e in picks if not e and p == s.name)
            thieves: dict[str, int] = {}
            for _, p, e in picks:
                if e and p != s.name and p != "none":
                    thieves[p] = thieves.get(p, 0) + 1
            matrix[s.name] = thieves
            n_should = max(1, len(should))
            recall = hits / n_should
            r.score = round(100 * (0.8 * recall + 0.2 * (1 - false_hits / max(1, len(should_not)))), 1)
            r.metrics = {"recall": f"{hits}/{len(should)}", "false_triggers": f"{false_hits}/{len(should_not)}",
                         "stolen_by": thieves, "samples": [{"prompt": p, "picked": k, "should_trigger": e}
                                                           for p, k, e in picks]}
            if recall < 0.6:
                r.findings.append(Finding(self.id, "medium", "Under-triggers", "discoverability", rule="recall",
                                          message=f"Picked for only {hits} of {len(should)} requests it should handle.",
                                          remediation="Put the words users actually say into the description."))
            if false_hits:
                r.findings.append(Finding(self.id, "low", "Over-triggers on near-miss requests", "discoverability",
                                          rule="precision", message=f"Picked for {false_hits} request(s) it should not handle.",
                                          remediation="Say what the skill is NOT for in the description."))
            for other, n in thieves.items():
                r.findings.append(Finding(self.id, "medium", f"Trigger collision with '{other}'", "duplication",
                                          rule="collision", message=f"'{other}' was chosen instead {n} time(s).",
                                          remediation="Narrow one of the two descriptions, or merge the skills."))
            r.verdict = "good" if recall >= 0.6 and not false_hits else "needs tuning"
            runs[s.rel or s.name] = r
        return runs, {"trigger_matrix": matrix, "llm_calls": llm.calls,
                      "skills_tested": min(len(skills), cap), "skills_total": len(skills)}
