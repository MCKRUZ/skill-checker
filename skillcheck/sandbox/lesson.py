"""Runs inside the sealed box. Lets SkillOpt learn from the study tasks, then has the original skill and SkillOpt's
proposal sit an exam SkillOpt never received. Reports raw scores; skillcheck decides, outside the box."""
from __future__ import annotations

import contextlib
import glob
import json
import os
import sys
from pathlib import Path

from skillopt_sleep.__main__ import main as skillopt
from skillopt_sleep.backend import get_backend
from skillopt_sleep.replay import replay_one
from skillopt_sleep.types import TaskRecord

WORK = "/tmp/work"
STAGED = f"{WORK}/.skillopt-sleep/staging/*"
TRIES = 3                                    # an AI answers differently each time, so each task is sat three times


def learn(model: str) -> int:
    with contextlib.redirect_stdout(sys.stderr):
        return skillopt(
            ["run", "--backend", "claude", "--model", model, "--project", WORK, "--claude-home", f"{WORK}/home/.claude",
             "--target-skill-path", f"{WORK}/skill/SKILL.md", "--tasks-file", f"{WORK}/study.json",
             "--edit-budget", "4", "--progress", "--preferences", Path("hints.txt").read_text(encoding="utf-8")])


def failed_calls() -> list[str]:
    found = []
    for path in glob.glob(f"{STAGED}/evidence.jsonl"):
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            if why := json.loads(line).get("error"):
                found.append(str(why)[:300])
    return found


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


def main() -> None:
    model = sys.argv[1]
    # Taken off the disk before SkillOpt starts: it works in this folder, and neither the exam nor the skill it is
    # marked against may be its to read ahead or change.
    exam = [TaskRecord.from_dict(t) for t in json.loads(Path("exam.json").read_text(encoding="utf-8"))]
    Path("exam.json").unlink()
    original = Path("skill/SKILL.md").read_text(encoding="utf-8")
    result: dict = {"learn_rc": learn(model), "errors": failed_calls(), "reports": 0, "proposed": False, "grades": {}}
    result["reports"] = len(glob.glob(f"{STAGED}/report.json"))
    proposals = glob.glob(f"{STAGED}/proposed_SKILL.md")
    if proposals and not result["errors"]:
        backend = get_backend("claude", model=model)
        proposal = Path(proposals[0]).read_text(encoding="utf-8")
        Path("proposal.md").write_text(proposal, encoding="utf-8", newline="\n")
        result["proposed"] = True
        for name, skill in (("original", original), ("proposal", proposal)):
            result["grades"][name], problems = sit(backend, exam, skill, name)
            result["errors"] += problems
    Path("lesson.json").write_text(json.dumps(result), encoding="utf-8")


if __name__ == "__main__":
    os.chdir(WORK)
    main()
