"""Microsoft's waza: does an AI agent do better work with this skill than without it?

Runs only in the sealed box. The agent is GitHub Copilot's, with the skill's text added, so the score is a strong hint
about Claude Code, not a measurement of it. It is information: it never changes a skill's verdict."""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any, Callable

from .sandbox import box
from .skill_tasks import SkillTasks, waza_files, waza_prompts

MAX_UNGRADED = 1
CLEAR = 2                                    # tasks of difference; one is within what chance does
NO_VERDICT = "Judge returned no verdict"
KEEP = 6000                                  # characters of each answer kept for reading


def score(folder: Path, name: str, tasks: SkillTasks, *, key: str, limit_usd: float, cancel: threading.Event,
          step: Callable[[str], None]) -> dict:
    """Each task done with and without the skill. Raises BoxError when there is no score to believe."""
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-._")[:60] or "skill"
    job = box.BoxJob(["waza", "run", "eval.yaml", "--baseline", "-o", "results.json", "--no-telemetry",
                      "--no-update-check", "-v"],
                     {**box.folder_files(folder, f"skills/{safe}"), **waza_files(tasks, safe)}, ["results.json"],
                     timeout=3600, stall_timeout=900)
    # waza puts the skill in front of the AI under this heading. The relay, outside the box, notes which tasks it came
    # with and which it didn't.
    seen = {"watch": f"Base directory for this skill: {box.WORK}/skills/{safe}",
            "prompts": waza_prompts(tasks)}
    step("Rehearsing for free")
    trial = box.run_job(job, key="", limit_usd=1.0, cancel=cancel, practice=True, **seen)
    _read(trial, tasks)
    step("Doing each task with and without the skill")
    result = box.run_job(job, key=key, limit_usd=limit_usd, cancel=cancel, **seen,
                         on_call=lambda calls, spent: step(f"{calls} AI calls, ${spent:.2f} so far"))
    return {**_read(result, tasks), "cost_usd": result.spent_usd, "calls": result.calls,
            "duration_s": round(result.duration, 1), "unfair": tasks.unfair}


def _read(result: box.BoxResult, tasks: SkillTasks) -> dict:
    """waza's exit code says "didn't help" and "went wrong" in ways that overlap, so only its results file counts."""
    if result.stopped:
        raise result.error(f"waza was stopped: {result.stopped}")
    every = set(range(len(tasks.tasks)))
    if result.seen_with != every or result.seen_without != every:
        raise result.error("waza didn't give the AI every task both with and without the skill, so there is no score")
    try:
        data = json.loads(result.files["results.json"])
        if data["is_baseline"] is not True:
            raise ValueError("no run without the skill")
        halves = [_half(data), _half(data["baseline_outcome"])]
        rows = [{"id": t.id, "prompt": t.prompt, "should_use": t.should_use, "checks": list(t.checks),
                 "with": halves[0][t.id], "without": halves[1][t.id]} for t in tasks.tasks]
    except (KeyError, ValueError, TypeError, AttributeError, IndexError) as e:
        raise result.error("waza's results couldn't be read") from e
    for row in rows:
        row["ungraded"] = row["with"]["passed"] is None or row["without"]["passed"] is None
    graded = [r for r in rows if not r["ungraded"]]
    if len(rows) - len(graded) > MAX_UNGRADED:
        raise result.error(f"Only {len(graded)} of {len(rows)} tasks could be graded")
    with_, without = (sum(r[half]["passed"] for r in graded) for half in ("with", "without"))
    reading = "unclear" if abs(with_ - without) < CLEAR else "better" if with_ > without else "worse"
    return {"with": with_, "without": without, "of": len(graded), "reading": reading, "tasks": rows}


def _half(data: dict[str, Any]) -> dict[str, dict]:
    """Each task's outcome. `passed` is None where the agent or the judge broke down: that says nothing of the skill."""
    found = {}
    for task in data["tasks"]:
        run = task["runs"][0]
        grade = (run.get("validations") or {}).get("checklist") or {}
        broke = run["status"] not in ("passed", "failed") or "passed" not in grade or grade["feedback"] == NO_VERDICT
        passed = None if broke else grade["passed"] is True
        missed = "" if passed else str(grade.get("feedback") or run.get("error_msg") or "")
        found[task["test_id"]] = {"passed": passed, "answer": str(run.get("final_output") or "")[:KEEP],
                                  "missed": missed[:KEEP]}
    return found
