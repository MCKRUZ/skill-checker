"""Runs every adapter against every skill (in parallel) and assembles the Report."""
from __future__ import annotations

import os
import platform
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import __version__
from .adapters import Context, build
from .compare import compare as compare_skills
from .library import analyze as analyze_library
from .models import Report, Skill, SkillResult, ToolRun
from .runner import docker_available
from .scoring import score
from .targets import resolve


def run_check(targets: list[str], ctx: Context, mode: str | None = None, refresh: bool = False,
              workers: int = 4, progress: Callable[[str], None] = lambda m: None) -> Report:
    skills: list[Skill] = []
    sources = []
    for i, t in enumerate(targets):
        root, found, source = resolve(t, refresh=refresh)
        sources.append(source)
        if len(targets) > 1:          # compare mode: each target must be exactly one skill
            if len(found) > 1:
                progress(f"  {t} holds {len(found)} skills; using the first ({found[0].rel}). "
                         f"Point at the skill folder to choose another.")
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
    progress(f"Found {len(skills)} skill(s). Mode: {mode}.")

    adapters = build(ctx)
    per_skill = [a for a in adapters if a.scope == "skill"]
    lib_adapters = [a for a in adapters if a.scope == "library"]
    results = {s.rel or s.name: SkillResult(skill=s) for s in skills}

    jobs = [(s, a) for s in skills for a in per_skill]
    done = 0
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futs = {pool.submit(a.execute, s, ctx): (s, a) for s, a in jobs}
        for fut in as_completed(futs):
            s, a = futs[fut]
            r: ToolRun = fut.result()
            results[s.rel or s.name].runs.append(r)
            done += 1
            tag = {"ok": f"{len(r.findings)} findings", "skipped": "skipped", "error": "error"}[r.status]
            progress(f"  [{done}/{len(jobs)}] {s.name} · {a.display}: {tag}")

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
        progress(f"  Running {a.display} across {len(skills)} skill(s)...")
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
        progress("  Library checks: overlap, name clashes, cross-skill privilege chains...")
        library, extra = analyze_library(skills, ctx)
        library.update(lib_meta)
        for key, fs in extra.items():
            if fs and key in results:
                tr = ToolRun(tool="library-overlap", display="Library overlap", kind="dedup", findings=fs,
                             verdict="overlaps" if fs else "distinct")
                results[key].runs.append(tr)
    elif lib_meta:
        library.update(lib_meta)

    for res in results.values():
        res.runs.sort(key=lambda r: order.get(r.tool, 999))
        score(res)

    comp = compare_skills(skills) if mode == "compare" and len(skills) >= 2 else {}
    tool_info = [a.info(ctx) for a in adapters]
    for t in tool_info:
        ok, why = next(a for a in adapters if a.id == t["id"]).available(ctx)
        t["will_run"], t["why_not"] = ok, why
    env = {"skillcheck": __version__, "python": sys.version.split()[0], "platform": platform.platform(),
           "llm": ctx.llm, "live": ctx.live, "upload": ctx.upload,
           "docker": docker_available() if ctx.live else None,
           "sources": sources, "host": platform.node()}
    return Report(mode=mode, target=" vs ".join(targets), generated_at=datetime.now().astimezone().isoformat(timespec="seconds"),
                  results=list(results.values()), library=library, compare=comp, environment=env, tools=tool_info)
