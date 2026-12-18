"""Runs every adapter against every skill (in parallel) and assembles the Report.

Progress is reported as structured events through `emit(event, data)`, so the CLI can print them and the
desktop app can stream them live. Event names: check.message, check.started, check.tool_started,
check.tool_done, check.skill_scored."""
from __future__ import annotations

import dataclasses
import os
import platform
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Callable

Emit = Callable[[str, dict], None]

from . import __version__
from .adapters import Context, build
from .compare import compare as compare_skills
from .library import analyze as analyze_library
from .models import Report, Skill, SkillResult, ToolRun
from .runner import docker_available
from .scoring import score
from .targets import resolve


def run_check(targets: list[str], ctx: Context, mode: str | None = None, refresh: bool = False,
              workers: int = 4, emit: Emit = lambda e, d: None) -> Report:
    skills: list[Skill] = []
    sources = []
    for i, t in enumerate(targets):
        root, found, source = resolve(t, refresh=refresh)
        sources.append(source)
        if len(targets) > 1:          # compare mode: each target must be exactly one skill
            if len(found) > 1:
                emit("check.message", {"text": f"{t} holds {len(found)} skills; using the first ({found[0].rel}). "
                                                f"Point at the skill folder to choose another."})
            s = found[0]
            s.label = chr(65 + i)
            s.rel = f"{s.label}: {s.name}"
            skills.append(s)
        else:
            ctx.target_root = root
            skills.extend(found)
    if mode is None:
        mode = "compare" if len(targets) > 1 else ("library" if len(skills) > 1 else "single")
    ctx.library_skills = skills

    adapters = build(ctx)
    per_skill = [a for a in adapters if a.scope == "skill"]
    lib_adapters = [a for a in adapters if a.scope == "library"]
    results = {s.rel or s.name: SkillResult(skill=s) for s in skills}

    jobs = [(s, a) for s in skills for a in per_skill]
    tool_list = []
    for a in adapters:
        ok, why = a.available(ctx)
        tool_list.append({"id": a.id, "display": a.display, "kind": a.kind, "scope": a.scope, "will_run": ok,
                          "why_not": why})
    emit("check.started", {"mode": mode, "skills": [{"key": s.rel or s.name, "name": s.name} for s in skills],
                           "tools": tool_list, "total": len(jobs)})

    def execute(s: Skill, a) -> ToolRun:
        if not ctx.cancelled():
            emit("check.tool_started", {"skill": s.rel or s.name, "tool": a.id, "display": a.display})
        return a.execute(s, ctx)

    done = 0
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futs = {pool.submit(execute, s, a): (s, a) for s, a in jobs}
        for fut in as_completed(futs):
            s, a = futs[fut]
            r: ToolRun = fut.result()
            results[s.rel or s.name].runs.append(r)
            done += 1
            emit("check.tool_done", {"skill": s.rel or s.name, "skill_name": s.name, "tool": a.id,
                                     "display": a.display, "kind": a.kind, "status": r.status, "reason": r.reason,
                                     "findings": len(r.findings), "counts": r.counts(), "verdict": r.verdict,
                                     "score": r.score, "duration_s": r.duration_s, "done": done, "total": len(jobs)})

    order = {a.id: i for i, a in enumerate(adapters)}
    lib_meta: dict = {}
    for a in lib_adapters:
        ok, why = a.available(ctx)
        if not ok:
            for res in results.values():
                tr = a.new_run()
                tr.status, tr.reason = "skipped", why
                res.runs.append(tr)
            continue
        emit("check.message", {"text": f"Running {a.display} across {len(skills)} skill(s)..."})
        try:
            runs, meta = a.run_library(skills, ctx)   # type: ignore[attr-defined]
            lib_meta[a.id] = meta
            for key, res in results.items():
                tr = runs.get(key)
                if tr is None:
                    tr = a.new_run()
                    tr.status, tr.reason = "skipped", "Over the per-run skill cap"
                res.runs.append(tr)
        except Exception as e:  # noqa: BLE001
            for res in results.values():
                tr = a.new_run()
                tr.status, tr.reason = "error", f"{type(e).__name__}: {e}"
                res.runs.append(tr)

    library: dict = {}
    if mode in ("library", "compare") and len(skills) > 1:
        emit("check.message", {"text": "Library checks: overlap, name clashes, cross-skill privilege chains..."})
        library, extra = analyze_library(skills, ctx)
        library.update(lib_meta)
        for key, fs in extra.items():
            if fs and key in results:
                tr = ToolRun(tool="library-overlap", display="Library overlap", kind="dedup", findings=fs,
                             verdict="overlaps" if fs else "distinct")
                results[key].runs.append(tr)
    elif lib_meta:
        library.update(lib_meta)

    for key, res in results.items():
        res.runs.sort(key=lambda r: order.get(r.tool, 999))
        score(res)
        emit("check.skill_scored", {"skill": key, "verdict": res.verdict, "scores": res.scores,
                                    "reasons": res.verdict_reasons})

    comp = compare_skills(skills) if mode == "compare" and len(skills) >= 2 else {}
    tool_info = [a.info(ctx) for a in adapters]
    for t in tool_info:
        a = next(a for a in adapters if a.id == t["id"])
        ok, why = a.available(ctx)
        t["will_run"], t["why_not"] = ok, why
        # Run… is offered only where starting this one checker by hand would really run it.
        t["startable"] = bool(a.explicit_start and not ok
                              and a.available(dataclasses.replace(ctx, only={a.id}))[0])
    env = {"skillcheck": __version__, "python": sys.version.split()[0], "platform": platform.platform(),
           "llm": ctx.llm, "live": ctx.live, "upload": ctx.upload,
           "docker": docker_available() if ctx.live else None,
           "sources": sources, "host": platform.node()}
    return Report(mode=mode, target=" vs ".join(targets), generated_at=datetime.now().astimezone().isoformat(timespec="seconds"),
                  results=list(results.values()), library=library, compare=comp, environment=env, tools=tool_info)
