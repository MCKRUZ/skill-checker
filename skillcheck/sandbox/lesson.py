"""Runs inside the sealed box. Lets SkillOpt learn from the study tasks for up to a few rounds (rounds.py), then has
the original skill and the best version sit an exam SkillOpt never received. Reports raw scores; skillcheck decides,
outside the box."""
from __future__ import annotations

import contextlib
import glob
import json
import os
import sys
import urllib.request
from pathlib import Path

from rounds import SPENT_PATH, Budget, RoundFailed, run
from skillopt_sleep.__main__ import main as skillopt
from skillopt_sleep.backend import get_backend
from skillopt_sleep.replay import replay_one
from skillopt_sleep.types import TaskRecord

WORK = "/tmp/work"
STAGING = f"{WORK}/.skillopt-sleep/staging/*"
TRIES = 3                                    # an AI answers differently each time, so each task is sat three times


def learn(model: str) -> int:
    with contextlib.redirect_stdout(sys.stderr):
        return skillopt(
            ["run", "--backend", "claude", "--model", model, "--project", WORK, "--claude-home", f"{WORK}/home/.claude",
             "--target-skill-path", f"{WORK}/skill/SKILL.md", "--tasks-file", f"{WORK}/study.json",
             "--edit-budget", "4", "--progress", "--preferences", Path("hints.txt").read_text(encoding="utf-8")])


def failed_calls(folders: list[str]) -> list[str]:
    found = []
    for folder in folders:
        for path in glob.glob(f"{folder}/evidence.jsonl"):
            for line in Path(path).read_text(encoding="utf-8").splitlines():
                if why := json.loads(line).get("error"):
                    found.append(str(why)[:300])
    return found


def one_round(model: str, base: str) -> str | None:
    """SkillOpt's proposal from `base`, or None. Only the staging folder this round made is read."""
    Path("skill/SKILL.md").write_text(base, encoding="utf-8", newline="\n")
    before = set(glob.glob(STAGING))
    code = learn(model)
    made = sorted(set(glob.glob(STAGING)) - before)
    if errors := failed_calls(made):
        raise RoundFailed(errors[0])
    if code != 0 or sum(len(glob.glob(f"{f}/report.json")) for f in made) != 1:
        raise RoundFailed(f"SkillOpt's run didn't finish (code {code})")
    proposals = [p for f in made for p in glob.glob(f"{f}/proposed_SKILL.md")]
    return Path(proposals[0]).read_text(encoding="utf-8") if proposals else None


def sit(backend, exam: list[TaskRecord], skill: str, name: str) -> tuple[dict[str, list[float]], list[str]]:
    """Each task's grades from 0 to 1, and what went wrong. An answer or grade that fails gets one more go."""
    grades: dict[str, list[float]] = {}
    problems: list[str] = []
    for task in exam:
        for number in range(1, TRIES + 1):
            why = ""
            for sample in (number, number + 100):
                result = replay_one(backend, task, skill, "", sample_id=sample)
                why = "" if result.response and not result.judge_rationale.startswith("judge-") \
                    else backend.last_call_error or result.judge_rationale or "no answer"
                if not why:
                    break
            if why:
                problems.append(f"{name}, {task.id}: {why[:300]}")
            else:
                grades.setdefault(task.id, []).append(result.soft)
            print(f"[exam] {name} {task.id} try {number}: {why or result.soft}", file=sys.stderr, flush=True)
    return grades, problems


def gate_score(backend, gate: list[TaskRecord], skill: str) -> float:
    grades, problems = sit(backend, gate, skill, "gate")
    if problems:
        raise RoundFailed(problems[0])
    tries = [g for task in grades.values() for g in task]
    return sum(tries) / len(tries)


def spent() -> tuple[float, float] | None:
    """What the relay says this run has spent and may spend, or None if it can't be read."""
    ask = urllib.request.Request(os.environ["ANTHROPIC_BASE_URL"].rstrip("/") + SPENT_PATH,
                                 headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"]})
    try:
        with urllib.request.urlopen(ask, timeout=30) as reply:      # the relay's own address, set by skillcheck
            seen = json.loads(reply.read())
        return float(seen["spent_usd"]), float(seen["limit_usd"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def main() -> None:
    model, most, patience = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    # Taken off the disk before SkillOpt starts: it works in this folder, and neither the exam nor the skill it is
    # marked against may be its to read ahead or change.
    exam = [TaskRecord.from_dict(t) for t in json.loads(Path("exam.json").read_text(encoding="utf-8"))]
    Path("exam.json").unlink()
    study = json.loads(Path("study.json").read_text(encoding="utf-8"))["tasks"]
    gate = [TaskRecord.from_dict(t) for t in study if t["split"] == "val"]
    original = Path("skill/SKILL.md").read_text(encoding="utf-8")
    backend = get_backend("claude", model=model)
    result: dict = {"errors": [], "rounds": [], "gate_original": None, "stop": "", "proposed": False, "grades": {}}
    try:
        found = run(original, learn=lambda base: one_round(model, base),
                    score=lambda skill: gate_score(backend, gate, skill),
                    budget=Budget(spent, gate_tasks=len(gate), exam_tasks=len(exam)), most=most, patience=patience)
    except RoundFailed as e:
        result["errors"].append(str(e)[:300])
    else:
        result.update(rounds=found.rounds, gate_original=found.gate_original, stop=found.stop)
        if found.best is not None:
            Path("proposal.md").write_text(found.best, encoding="utf-8", newline="\n")
            result["proposed"] = True
            for name, skill in (("original", original), ("proposal", found.best)):
                result["grades"][name], problems = sit(backend, exam, skill, name)
                result["errors"] += problems
    Path("lesson.json").write_text(json.dumps(result), encoding="utf-8")


if __name__ == "__main__":
    os.chdir(WORK)
    main()
