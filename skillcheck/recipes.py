"""Tool recipes: add a checker or a maker without writing an adapter.

A recipe is a JSON file in `<home>/recipes/`. The program runs as an argument list (never through a shell);
these placeholders in arguments are replaced with paths (other text in braces, such as inline code, is left
exactly as written):

    {skill_dir}  the skill folder being checked        {skill_md}  its SKILL.md
    {skill_name} the skill's name                      {out_file}  a file the tool may write its report to
    {workdir}    (makers) the folder the maker edits; the brief arrives on stdin

Checker example (SARIF on stdout):

    {"id": "my-scanner", "name": "My scanner", "role": "checker", "kind": "security",
     "command": ["my-scanner", "scan", "{skill_dir}", "--format", "sarif"],
     "parse": {"format": "sarif"}}

Parse formats:
    sarif      SARIF 2.1 (results -> findings)
    json       {"findings": "dotted.path.to.list", "fields": {"title": "msg", "severity": "level", ...},
                "severity_map": {"E": "high"}, "score": "dotted.path", "verdict": "dotted.path"}
    exit_code  {"fail_codes": [1], "severity": "high", "title": "..."}: a failing exit code is one finding
    lines      {"pattern": "regex with named groups title, severity, file, line, rule"}
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .adapters.base import Adapter, Context
from .models import KINDS, Finding, Skill, ToolRun, categorize, norm_severity
from .runner import run, short_err, which

ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,47}\Z")
ROLES = ("checker", "maker")
FORMATS = ("sarif", "json", "exit_code", "lines")
OPT_INS = ("", "llm", "live", "upload")
CHECKER_FIELDS = {"skill_dir", "skill_md", "skill_name", "out_file"}
MAKER_FIELDS = {"workdir"}
PLACEHOLDER = re.compile(r"\{(" + "|".join(sorted(CHECKER_FIELDS | MAKER_FIELDS)) + r")\}")
FINDING_FIELDS = ("title", "severity", "file", "line", "rule", "message", "remediation", "category")
MAX_FINDINGS = 500


class RecipeError(ValueError):
    pass


@dataclass(frozen=True)
class Recipe:
    id: str
    name: str
    role: str
    command: tuple[str, ...]
    kind: str = "quality"
    description: str = ""
    homepage: str = ""
    install: str = ""
    requires: tuple[str, ...] = ()
    timeout: int | None = None
    output: str = "stdout"
    opt_in: str = ""
    parse: dict = field(default_factory=dict)
    path: str = ""

    def to_dict(self) -> dict:
        data = {k: v for k, v in self.__dict__.items() if k != "path"}
        return {**data, "command": list(self.command), "requires": list(self.requires)}


def _need(cond: bool, message: str) -> None:
    if not cond:
        raise RecipeError(message)


def parse_recipe(data: Any, path: str = "") -> Recipe:
    """Validate a recipe (as loaded from JSON). Raises RecipeError saying what is wrong."""
    _need(isinstance(data, dict), "A recipe is a JSON object")
    rid = data.get("id")
    _need(isinstance(rid, str) and bool(ID.match(rid)), "id: 2-48 lowercase letters, digits and hyphens")
    role = data.get("role", "checker")
    _need(role in ROLES, f"role: one of {', '.join(ROLES)}")
    cmd = data.get("command")
    _need(isinstance(cmd, list) and bool(cmd) and all(isinstance(a, str) and a for a in cmd),
          "command: a non-empty list of strings (the program, then its arguments)")
    _need(not PLACEHOLDER.search(cmd[0]), "command: the program itself can't be a placeholder")
    allowed = CHECKER_FIELDS if role == "checker" else MAKER_FIELDS
    for arg in cmd[1:]:
        for name in PLACEHOLDER.findall(arg):
            _need(name in allowed, f"command: unknown placeholder {{{name}}} for a {role}")
    kind = data.get("kind", "quality")
    _need(role == "maker" or kind in KINDS, f"kind: one of {', '.join(KINDS)}")
    requires = data.get("requires", [cmd[0]])
    _need(isinstance(requires, list) and all(isinstance(r, str) for r in requires), "requires: a list of programs")
    timeout = data.get("timeout")
    _need(timeout is None or (isinstance(timeout, int) and 5 <= timeout <= 7200), "timeout: seconds, 5 to 7200")
    output = data.get("output", "stdout")
    _need(output in ("stdout", "file"), "output: stdout or file")
    opt_in = data.get("opt_in", "")
    _need(opt_in in OPT_INS, "opt_in: '', llm, live or upload")
    parse = data.get("parse", {"format": "exit_code"} if role == "checker" else {})
    _need(isinstance(parse, dict), "parse: an object")
    if role == "checker":
        _need(parse.get("format") in FORMATS, f"parse.format: one of {', '.join(FORMATS)}")
        if parse["format"] == "lines":
            try:
                re.compile(str(parse.get("pattern", "")))
            except re.error as e:
                raise RecipeError(f"parse.pattern: {e}") from None
        if output == "file":
            _need(any("{out_file}" in a for a in cmd), "output is file, so the command needs {out_file}")
    for key in ("name", "description", "homepage", "install"):
        _need(isinstance(data.get(key, ""), str), f"{key}: text")
    return Recipe(id=rid, name=data.get("name") or rid, role=role, command=tuple(cmd), kind=kind,
                  description=data.get("description", ""), homepage=data.get("homepage", ""),
                  install=data.get("install", ""), requires=tuple(requires), timeout=timeout, output=output,
                  opt_in=opt_in, parse=parse, path=path)


def load_recipes(folder: Path) -> tuple[list[Recipe], list[dict]]:
    """Every valid recipe in the folder, and an error entry for each file that isn't one."""
    recipes: list[Recipe] = []
    errors: list[dict] = []
    if not folder.is_dir():
        return recipes, errors
    seen: set[str] = set()
    for f in sorted(folder.glob("*.json")):
        try:
            recipe = parse_recipe(json.loads(f.read_text(encoding="utf-8")), str(f))
            _need(recipe.id not in seen, f"another recipe already uses the id {recipe.id}")
        except (RecipeError, ValueError, OSError) as e:
            errors.append({"file": str(f), "error": str(e)})
            continue
        seen.add(recipe.id)
        recipes.append(recipe)
    return recipes, errors


def fill(args: tuple[str, ...], values: dict[str, str]) -> list[str]:
    return [args[0]] + [PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), a) for a in args[1:]]


# ---------------------------------------------------------------------------------------------- parsing
def _dig(data: Any, path: str) -> Any:
    for part in [p for p in path.split(".") if p]:
        if isinstance(data, dict):
            data = data.get(part)
        elif isinstance(data, list) and part.isdigit() and int(part) < len(data):
            data = data[int(part)]
        else:
            return None
    return data


def _finding(tool: str, values: dict, severity_map: dict, default_sev: str) -> Finding:
    raw_sev = values.get("severity")
    sev = severity_map.get(str(raw_sev), raw_sev) if raw_sev is not None else default_sev
    line = values.get("line")
    try:
        line = int(line) if line not in (None, "") else None
    except (TypeError, ValueError):
        line = None
    title = str(values.get("title") or values.get("rule") or "Finding")[:300]
    message = str(values.get("message") or "")
    return Finding(tool=tool, severity=norm_severity(sev), title=title,
                   category=categorize(values.get("category"), values.get("rule"), title, message),
                   rule=str(values.get("rule") or ""), message=message[:2000], file=str(values.get("file") or ""),
                   line=line, remediation=str(values.get("remediation") or "")[:1000])


def parse_sarif(tool: str, data: Any) -> list[Finding]:
    out = []
    levels = {"error": "high", "warning": "medium", "note": "low", "none": "info"}
    for run_ in (data or {}).get("runs", []) if isinstance(data, dict) else []:
        for r in run_.get("results", []) or []:
            loc = ((r.get("locations") or [{}])[0] or {}).get("physicalLocation", {})
            props = r.get("properties") or {}
            out.append(_finding(tool, {
                "title": _dig(r, "message.text") or r.get("ruleId"), "rule": r.get("ruleId"),
                "severity": props.get("severity") or levels.get(str(r.get("level", "warning")), "medium"),
                "file": _dig(loc, "artifactLocation.uri"), "line": _dig(loc, "region.startLine"),
                "category": props.get("category")}, {}, "medium"))
    return out


def parse_json(tool: str, data: Any, spec: dict) -> list[Finding]:
    items = _dig(data, spec.get("findings", "")) if spec.get("findings") else data
    if not isinstance(items, list):
        raise RecipeError(f"parse.findings {spec.get('findings', '(root)')!r} is not a list in the output")
    fields = {k: v for k, v in (spec.get("fields") or {}).items() if k in FINDING_FIELDS}
    sev_map = {str(k): v for k, v in (spec.get("severity_map") or {}).items()}
    default = spec.get("default_severity", "medium")
    return [_finding(tool, {k: _dig(item, path) for k, path in fields.items()}, sev_map, default)
            for item in items[:MAX_FINDINGS] if isinstance(item, dict)]


def parse_lines(tool: str, text: str, spec: dict) -> list[Finding]:
    pattern = re.compile(str(spec.get("pattern", "")))
    default = spec.get("severity", "medium")
    out = []
    for line in text.splitlines():
        m = pattern.search(line)
        if m:
            out.append(_finding(tool, {"title": line.strip(), **m.groupdict()}, {}, default))
        if len(out) >= MAX_FINDINGS:
            break
    return out


# ---------------------------------------------------------------------------------------------- checker
class RecipeAdapter(Adapter):
    scope = "skill"

    def __init__(self, recipe: Recipe) -> None:
        self.recipe = recipe
        self.id = recipe.id
        self.display = recipe.name
        self.kind = recipe.kind
        self.homepage = recipe.homepage
        self.install = recipe.install
        self.bins = recipe.requires[:1]
        self.opt_in = recipe.opt_in
        self.description = recipe.description

    def binary(self) -> str | None:
        for b in self.recipe.requires:
            if not which(b):
                return None
        return which(self.recipe.command[0]) or (self.recipe.command[0] if Path(self.recipe.command[0]).is_file()
                                                 else None)

    def available(self, ctx: Context) -> tuple[bool, str]:
        ok, why = super().available(ctx)
        if ok and not self.binary():
            return False, f"Not installed ({self.recipe.install or self.recipe.command[0]})"
        return ok, why

    def info(self, ctx: Context | None = None) -> dict:
        return {**super().info(ctx), "installed": bool(self.binary()), "path": self.binary() or "",
                "recipe_path": self.recipe.path}

    def run(self, skill: Skill, ctx: Context) -> ToolRun:
        r = self.new_run()
        out_file = ctx.raw_path(skill, self.id, "out")
        cmd = fill(self.recipe.command, {"skill_dir": skill.path, "skill_md": str(Path(skill.path) / "SKILL.md"),
                                         "skill_name": skill.name, "out_file": str(out_file)})
        cmd[0] = self.binary() or cmd[0]
        res = run(cmd, timeout=self.recipe.timeout or ctx.timeout, cwd=skill.path)
        if res.timed_out:
            r.status, r.reason = "error", f"Timed out after {self.recipe.timeout or ctx.timeout}s"
            return r
        text = out_file.read_text(encoding="utf-8", errors="replace") if self.recipe.output == "file" \
            and out_file.is_file() else res.stdout
        if self.recipe.output == "stdout":
            out_file.write_text(text, encoding="utf-8")
        r.raw_file = str(out_file)
        spec = self.recipe.parse
        try:
            r.findings = self._parse(spec, text, res.rc)
        except (RecipeError, ValueError) as e:
            r.status, r.reason = "error", f"{e}; {short_err(res)}" if res.rc else str(e)
            return r
        if spec["format"] in ("json", "sarif") and spec.get("score"):
            score = _dig(json.loads(text), spec["score"])
            r.score = float(score) if isinstance(score, (int, float)) else None
        if spec["format"] == "json" and spec.get("verdict"):
            r.verdict = str(_dig(json.loads(text), spec["verdict"]) or "")
        return r

    def _parse(self, spec: dict, text: str, rc: int) -> list[Finding]:
        fmt = spec["format"]
        if fmt == "exit_code":
            if rc == 0:
                return []
            if rc in (spec.get("fail_codes") or [1]):
                return [_finding(self.id, {"title": spec.get("title") or f"{self.display} failed the skill",
                                           "message": text.strip()[-1500:]}, {}, spec.get("severity", "high"))]
            raise RecipeError(f"exit code {rc}")
        if fmt == "lines":
            return parse_lines(self.id, text, spec)
        if not text.strip():
            raise RecipeError(f"no output (exit code {rc})")
        data = json.loads(text)
        return parse_sarif(self.id, data) if fmt == "sarif" else parse_json(self.id, data, spec)


def recipe_adapters(folder: Path) -> list[Adapter]:
    return [RecipeAdapter(r) for r in load_recipes(folder)[0] if r.role == "checker"]
