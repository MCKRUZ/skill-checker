"""Microsoft's waza: does an AI agent do better work with this skill than without it?

Runs only in the sealed box. The agent is GitHub Copilot's, with the skill's text added, so the score is a strong hint
about Claude Code, not a measurement of it. It is information: it never changes a skill's verdict.

The score counts checks, not tasks: an answer that misses one small thing of four isn't a failed answer."""
from __future__ import annotations

import re
import threading
from itertools import product
from pathlib import Path
from typing import Any, Callable

from .sandbox import box, box_text
from .skill_tasks import SkillTasks, waza_files, waza_prompts

MOST = 0.85                                  # of the checks must be marked in both halves, or there is no score
CHANCE = 0.05                                # a gap that chance makes more often than this is no clear difference
NO_VERDICT = "Judge returned no verdict"
KEEP = 6000                                  # characters of each answer kept for reading
FULL = 64 * 1024                             # characters handed over; skillcheck keeps them apart (service/answers.py)
REJECT = -0.05                               # a share of the checks lost that rules a skill out, whatever it saves


def score(folder: Path, name: str, tasks: SkillTasks, *, model: str, key: str, limit_usd: float, cancel: threading.Event,
          step: Callable[[str], None]) -> dict:
    """Each task done with and without the skill. Raises BoxError when there is no score to believe."""
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-._")[:60] or "skill"
    job = box.BoxJob(["waza", "run", "eval.yaml", "--baseline", "-o", "results.json", "--no-telemetry",
                      "--no-update-check", "-v"],
                     {**box.folder_files(folder, f"skills/{safe}"), **waza_files(tasks, safe, model)}, ["results.json"],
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
    counts = _read(result, tasks)
    return {**counts, "cost_usd": result.spent_usd, "calls": result.calls, "duration_s": round(result.duration, 1),
            "unfair": tasks.unfair, "cost_with_usd": result.spent_with_usd,
            "cost_without_usd": result.spent_without_usd, "worth": worth(counts, result.spent_with_usd, result.spent_without_usd)}


def worth(counts: dict, cost_with: float, cost_without: float) -> dict | None:
    """Whether the skill is worth what it costs: one of five labels from AWS's sample-agent-skill-eval (MIT-0),
    from the change in checks met and the change in what the AI's calls cost. A gap the chance test calls unclear
    counts as no change. None when the half without the skill cost nothing, so there is nothing to compare."""
    if cost_without <= 0 or not counts.get("of"):
        return None
    shift = (counts["with"] - counts["without"]) / counts["of"]
    quality = 0.0 if counts["reading"] == "unclear" else shift
    cost = (cost_with - cost_without) / cost_without
    if quality <= REJECT:
        label = "rejected"
    elif quality >= 0 and cost <= 0:
        label = "better_on_both"
    elif quality > 0:
        label = "worth_the_cost"
    elif cost < 0:
        label = "cheaper_but_weaker"
    else:
        label = "worse_on_both"
    return {"label": label, "quality_change": round(shift, 4), "cost_change": round(cost, 4)}


def _read(result: box.BoxResult, tasks: SkillTasks) -> dict:
    """waza's exit code says "didn't help" and "went wrong" in ways that overlap, so only its results file counts."""
    if result.stopped:
        raise result.error(f"waza was stopped: {result.stopped}")
    every = set(range(len(tasks.tasks)))
    if result.seen_with != every or result.seen_without != every:
        raise result.error("waza didn't give the AI every task both with and without the skill, so there is no score")
    try:
        data = box_text.json_text(result.files["results.json"])
        if data["is_baseline"] is not True:
            raise ValueError("no run without the skill")
        runs = [{t["test_id"]: t["runs"][0] for t in half["tasks"]} for half in (data, data["baseline_outcome"])]
        if result.practice:                                 # the scripted judge can't tell the checks apart
            if not all(_grade(half[t.id]).get("details", {}).get("passes") for half in runs for t in tasks.tasks):
                raise result.error("The judge's marks didn't come through")
            return {}
        rows = [{"id": t.id, "prompt": t.prompt, "should_use": t.should_use, "checks": list(t.checks),
                 "with": _answer(runs[0][t.id], t.checks), "without": _answer(runs[1][t.id], t.checks)}
                for t in tasks.tasks]
    except (KeyError, ValueError, TypeError, AttributeError, IndexError) as e:
        raise result.error("waza's results couldn't be read") from e
    return {**_count(rows, result), "per": "check", "tasks": rows}


def _count(rows: list[dict], result: box.BoxResult) -> dict:
    """The checks met in each half. One that went unmarked in either half is left out of both."""
    pairs = [[(a["met"], b["met"]) for a, b in zip(row["with"]["marks"], row["without"]["marks"], strict=True)
              if a["met"] is not None and b["met"] is not None] for row in rows]
    asked, of = sum(len(row["checks"]) for row in rows), sum(map(len, pairs))
    if of < MOST * asked:
        raise result.error(f"Only {of} of {asked} checks could be graded")
    with_, without = (sum(pair[side] for task in pairs for pair in task) for side in (0, 1))
    clear = _by_chance([sum(a - b for a, b in task) for task in pairs]) <= CHANCE
    reading = "unclear" if not clear else "better" if with_ > without else "worse"
    return {"with": with_, "without": without, "of": of, "reading": reading}


def _by_chance(gaps: list[int]) -> float:
    """How often a total gap this big would turn up if the skill did nothing, so that each task's gap could as well have
    gone the other way. It goes by task because the checks of one task are met or missed together."""
    gaps = [g for g in gaps if g]
    flips = [abs(sum(sign * g for sign, g in zip(signs, gaps))) for signs in product((1, -1), repeat=len(gaps))]
    return sum(total >= abs(sum(gaps)) for total in flips) / len(flips)


def _grade(run: dict[str, Any]) -> dict[str, Any]:
    return (run.get("validations") or {}).get("checklist") or {}


def _answer(run: dict[str, Any], checks: tuple[str, ...]) -> dict:
    """One answer and its marks. They are all None where the agent or the judge broke down: that says nothing of the
    skill. `clipped` where the answer was too long to keep whole."""
    grade = _grade(run)
    broke = run["status"] not in ("passed", "failed") or grade.get("feedback", NO_VERDICT) == NO_VERDICT
    error = str(grade.get("feedback") or run.get("error_msg") or "It was never graded") if broke else ""
    answer = str(run.get("final_output") or "")
    return {"answer": answer[:FULL], "error": error[:KEEP],
            "marks": _marks({} if broke else grade.get("details") or {}, checks),
            **({"clipped": True} if len(answer) > FULL else {})}


def _marks(details: dict[str, Any], checks: tuple[str, ...]) -> list[dict]:
    """The judge's mark for each check, by the number it gave or the check it quoted. A check it skipped, or marked both
    ways, has none."""
    said: dict[int, list[tuple[bool, str]]] = {}
    for field, met in (("passes", True), ("failures", False)):
        for mark in re.split(r"(?:^|;)(?:pass|fail): ", str(details.get(field) or "")):
            for number, check in enumerate(checks, 1):      # word for word only: matching a paraphrase is a guess
                words = r"\s+".join(map(re.escape, check.strip(" .").split()))
                if found := re.match(rf"\s*(?:(?:check )?#?{number}\b|{words}(?=\s*(?:[.:]|$)))[\s.:)]*(.*)", mark,
                                     re.I | re.S):
                    said.setdefault(number, []).append((met, found[1]))
    marks = []
    for number in range(1, len(checks) + 1):
        met = {m for m, _ in said.get(number, [])}
        why = "; ".join(w for m, w in said.get(number, []) if not m and w)
        marks.append({"met": met.pop() if len(met) == 1 else None, "why": why[:KEEP]})
    return marks
