"""Claude Code's own `claude plugin eval`: does Claude Code do better work with this skill than without it?

Runs only in the sealed box, on the same test tasks as waza. Unlike waza it measures Claude Code itself, and it also
says whether Claude picked the skill. It is information: it never changes a skill's verdict.

The skill is wrapped as a one-skill plugin. Each task becomes a case with one judged check per line, and the eval runs
it once with the plugin and once without. The results' shape was read from a free run through the practice relay
(claude plugin eval 2.1.329, 2026-12-20); Claude Code's docs don't name every field."""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any, Callable

from .sandbox import box, box_text
from .skill_tasks import SkillTask, SkillTasks, waza_prompts
from .waza import FULL, KEEP, MOST, worth, _count

HELPER = Path(box.__file__).parent / "eval_answers.py"
JUDGE = "claude-haiku-5-5"                  # a model that does no task, so the relay can tell the judge apart
CEILING = 0.9                                # of the limit, for the eval's own stop; the relay holds the hard limit
TOOLS = '["Read", "Glob", "Grep", "Skill"]'  # no shell and no helpers, so a run stays small and stays in its folder
NOTES = ("In a check, \"the answer\" is the thing the person asked for. Notes the reply adds around it can help meet "
         "a check but never count against it, unless the person asked for that thing and nothing else.")


def score(folder: Path, name: str, tasks: SkillTasks, *, model: str, key: str, limit_usd: float, cancel: threading.Event,
          step: Callable[[str], None]) -> dict:
    """Each task done with and without the skill. Raises BoxError when there is no score to believe."""
    safe = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")[:50] or "skill"
    plugin = f"skillcheck-{safe}"
    job = _eval_job("with-without", model, limit_usd,
                    {**box.folder_files(folder, f"plugin/skills/{safe}"), **files(tasks, plugin, safe)})
    # Claude Code lists a plugin's skill as plugin:skill, and only in the half that has the plugin.
    seen = {"watch": f"{plugin}:{safe}", "prompts": waza_prompts(tasks), "judge_model": JUDGE}
    step("Rehearsing for free")
    _read(box.run_job(job, key="", limit_usd=1.0, cancel=cancel, practice=True, **seen), tasks)
    step("Claude Code is doing each task with and without the skill")
    result = box.run_job(job, key=key, limit_usd=limit_usd, cancel=cancel, **seen,
                         on_call=lambda calls, spent: step(f"{calls} AI calls, ${spent:.2f} so far"))
    counts = _read(result, tasks)
    return {**counts, "tool": "claude", "cost_usd": result.spent_usd, "calls": result.calls,
            "duration_s": round(result.duration, 1), "unfair": tasks.unfair, "cost_with_usd": result.spent_with_usd,
            "cost_without_usd": result.spent_without_usd,
            "worth": worth(counts, result.spent_with_usd, result.spent_without_usd)}


def baseline(tasks: SkillTasks, *, model: str, key: str, limit_usd: float, cancel: threading.Event,
             step: Callable[[str], None]) -> dict:
    """Claude Code on the practice tasks with no skill at all: where it falls short before a skill is written. The
    plugin holds only the eval cases and no baseline arm runs, so the eval's one arm has no skill. Gate and exam tasks
    stay out: they judge the skill this leads to. Raises BoxError when there is nothing to believe."""
    practice = SkillTasks(tuple(t for t in tasks.tasks if t.group == "learn"), tasks.unfair)
    job = _eval_job("none", model, limit_usd, files(practice, "skillcheck-draft", "", picked=False))
    seen = {"watch": "", "prompts": waza_prompts(practice), "judge_model": JUDGE}
    step("Rehearsing for free")
    _read_alone(box.run_job(job, key="", limit_usd=1.0, cancel=cancel, practice=True, **seen), practice)
    step("Claude Code is trying the practice tasks with no skill")
    result = box.run_job(job, key=key, limit_usd=limit_usd, cancel=cancel, **seen,
                         on_call=lambda calls, spent: step(f"{calls} AI calls, ${spent:.2f} so far"))
    return {"tasks": _read_alone(result, practice), "cost_usd": result.spent_usd, "calls": result.calls}


def _eval_job(ablation: str, model: str, limit_usd: float, plugin: dict[str, bytes]) -> box.BoxJob:
    """`claude plugin eval` run through the box's helper, which keeps each run's whole answer (answers.json). Python
    runs isolated (-I), so nothing the eval leaves in the work folder is imported in its place."""
    return box.BoxJob(["python", "-I", "eval_answers.py", "claude", "plugin", "eval", "plugin", "--ablation", ablation,
                       "--trust-plugin", "--no-publish", "-j", "1", "--runs", "1", "--model", model,
                       "--judge-model", JUDGE, "--disallow-tools", "Agent", "--threshold", "0",
                       "--max-cost-usd", f"{limit_usd * CEILING:.2f}", "--json", "results.json"],
                      {**plugin, "eval_answers.py": HELPER.read_bytes()}, ["results.json", "answers.json"],
                      timeout=3600, stall_timeout=900)


def _whole(result: box.BoxResult) -> dict[str, dict[str, dict]]:
    """The helper's whole answers by task and half, each {"text", "clipped"}: clipped where its end is gone. It is the
    box's file, so anything not of its shape counts as none: the judge's excerpt is still there to show."""
    try:
        data = box_text.json_text(result.files.get("answers.json") or b"{}")
    except (ValueError, RecursionError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {case: {arm: {"text": got["text"][:FULL], "clipped": got.get("clipped") is True or len(got["text"]) > FULL}
                   for arm, got in halves.items()} for case, halves in data.items()
            if isinstance(halves, dict) and halves.keys() <= {"with", "without"}
            and all(isinstance(got, dict) and isinstance(got.get("text"), str) for got in halves.values())}


def _read_alone(result: box.BoxResult, tasks: SkillTasks) -> list[dict]:
    """Each practice task's one no-skill answer and its marks."""
    if result.stopped:
        raise result.error(f"claude plugin eval was stopped: {result.stopped}")
    if result.seen_without != set(range(len(tasks.tasks))):
        raise result.error("Claude Code wasn't given every practice task")
    try:
        data = box_text.json_text(result.files["results.json"])
        if data.get("partial"):
            raise ValueError(f"the run ended early: {data.get('partialReason')}")
        arms = {c["name"]: list(c["arms"].values()) for c in data["cases"]}
        if any(len(found) != 1 for found in arms.values()):
            raise ValueError("it ran more than the one arm with no skill")
        runs = [arms[t.id][0][0] for t in tasks.tasks]
        if result.practice:                                 # the scripted judge passes everything
            if not all(_grades(run)[f"check-{n:02d}"]["passed"] for run, t in zip(runs, tasks.tasks, strict=True)
                       for n in range(1, len(t.checks) + 1)):
                raise result.error("The judge's marks didn't come through")
            return []
        whole = _whole(result)          # with --ablation none the eval's one arm is named "with" (2.1.353, 2026-12-26)
        rows = [{"id": t.id, "prompt": t.prompt, "checks": list(t.checks),
                 "without": _answer(run, t, whole.get(t.id, {}).get("with"))}
                for t, run in zip(tasks.tasks, runs, strict=True)]
    except (KeyError, ValueError, TypeError, AttributeError, IndexError, OverflowError, RecursionError) as e:
        raise result.error(f"claude plugin eval's results couldn't be read: {str(e)[:KEEP]}") from e
    asked = sum(len(t.checks) for t in tasks.tasks)
    of = sum(m["met"] is not None for row in rows for m in row["without"]["marks"])
    if of < MOST * asked:                                   # unmarked is not met: the draft would learn nothing
        raise result.error(f"Only {of} of {asked} checks could be graded")
    return rows


def files(tasks: SkillTasks, plugin: str, skill: str, *, picked: bool = True) -> dict[str, bytes]:
    """The plugin's manifest and one eval case per task, with a judged check per line, and a note of whether Claude
    picked `skill` unless `picked` is off."""
    out = {"plugin/.claude-plugin/plugin.json": json.dumps(
        {"name": plugin, "version": "0.0.0", "description": "A skill under test by skillcheck"}).encode()}
    for task, prompt in zip(tasks.tasks, waza_prompts(tasks), strict=True):
        case = f"plugin/evals/{task.id}"
        out[f"{case}/prompt.md"] = (f"---\nname: {task.id}\nruns: 1\nmax_turns: 10\ntimeout_seconds: 600\n"
                                    f"allowed_tools: {TOOLS}\n---\n{prompt}\n").encode()
        for n, check in enumerate(task.checks, 1):
            out[f"{case}/graders/check-{n:02d}.md"] = _check(task, check).encode()
        if not picked:
            continue
        # Only a note: the eval leaves a Skill grader out of both halves' scores. Claude Code offers skills of its
        # own as well, so only a call to this one counts, by its plugin name or its own.
        wanted = "min: 1" if task.should_use else "min: 0\nmax: 0"
        named = f"""input_match: '"skill"\\s*:\\s*"(?:{plugin}:)?{skill}"'"""
        out[f"{case}/graders/picked-skill.md"] = f"---\ntype: tool_used\ntool: Skill\n{named}\n{wanted}\n---\n".encode()
    return out


def _check(task: SkillTask, check: str) -> str:
    good, said = (_clean(text) for text in (task.expected, check))
    return (f"---\ntype: llm\nweight: 1\n---\nA good answer: {good}\n\nThe check: {said}\n\n"
            f"Pass the answer if it meets this check, judged only on what the check says. {NOTES}\n")


def _clean(text: str) -> str:
    return "".join(c for c in text if c in "\n\t" or c.isprintable()).strip()


def _read(result: box.BoxResult, tasks: SkillTasks) -> dict:
    """Only the results file counts: the eval's exit code mixes a low score with a failure."""
    if result.stopped:
        raise result.error(f"claude plugin eval was stopped: {result.stopped}")
    every = set(range(len(tasks.tasks)))
    if result.seen_with != every or result.seen_without != every:
        raise result.error("Claude Code wasn't given every task both with and without the skill, so there is no "
                           "score")
    try:
        data = box_text.json_text(result.files["results.json"])
        if data.get("partial"):
            raise ValueError(f"the run ended early: {data.get('partialReason')}")
        cases = {c["name"]: c["arms"] for c in data["cases"]}
        halves = [[cases[t.id][arm][0] for t in tasks.tasks] for arm in ("with", "without")]
        if result.practice:                                 # the scripted judge passes everything
            if not all(_grades(run)[f"check-{n:02d}"]["passed"] for half in halves for run, t in
                       zip(half, tasks.tasks, strict=True) for n in range(1, len(t.checks) + 1)):
                raise result.error("The judge's marks didn't come through")
            return {}
        whole = _whole(result)
        rows = [{"id": t.id, "prompt": t.prompt, "should_use": t.should_use, "checks": list(t.checks),
                 "with": _answer(w, t, whole.get(t.id, {}).get("with")),
                 "without": _answer(o, t, whole.get(t.id, {}).get("without")), "used_skill": _used(w, t)}
                for t, w, o in zip(tasks.tasks, *halves, strict=True)]
    except (KeyError, ValueError, TypeError, AttributeError, IndexError) as e:
        raise result.error(f"claude plugin eval's results couldn't be read: {e}") from e
    return {**_count(rows, result), "per": "check", "tasks": rows}


def _grades(run: dict[str, Any]) -> dict[str, dict]:
    return {g["name"]: g for g in run.get("graders") or []}


def _answer(run: dict[str, Any], task: SkillTask, whole: dict | None = None) -> dict:
    """One answer and its marks. They are all None where the run broke: that says nothing of the skill. The answer is
    Claude's own where the box's helper kept it (`whole` true, and `clipped` if its end is gone), or else only what the
    first judge was shown."""
    grades, broke = _grades(run), str(run.get("error") or "")
    marks = []
    for n in range(1, len(task.checks) + 1):
        grade = None if broke or run.get("skippedPaidGraders") else grades.get(f"check-{n:02d}")
        met = grade.get("passed") if grade else None
        why = str(grade.get("explanation") or "") if grade and met is False else ""
        marks.append({"met": met if isinstance(met, bool) else None, "why": why[:KEEP]})
    first = grades.get("check-01") or {}
    evidence = str(first.get("evidence") or "")
    answer = whole["text"] if whole is not None else evidence[:FULL]
    clipped = whole["clipped"] if whole is not None else len(evidence) > FULL
    return {"answer": answer, "whole": whole is not None, "error": broke[:KEEP], "marks": marks,
            **({"clipped": True} if clipped else {})}


def _used(run: dict[str, Any], task: SkillTask) -> bool | None:
    """Whether Claude used the skill in the half that had it. The grader passes when Claude did as it should, which
    for a task the skill should stay out of means not using it."""
    grade = _grades(run).get("picked-skill")
    passed = grade.get("passed") if grade else None
    return None if not isinstance(passed, bool) else passed if task.should_use else not passed
