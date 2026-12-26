"""Microsoft's SkillOpt: proposes rules to add to a skill, and keeps them only if they help.

Runs only in the sealed box, for up to ROUNDS rounds (sandbox/rounds.py). It works on SKILL.md alone and judges written
answers. Its own gate is one answer per task, so skillcheck scores each proposal again on the gate tasks, three answers
per task, and the best version must also beat the original on an exam SkillOpt never received."""
from __future__ import annotations

import json
import math
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .sandbox import box, box_text, rounds
from .skill_tasks import SkillTasks, skillopt_files

TRIES = 3                                    # matches sandbox/lesson.py
MARGIN = 0.1                                 # of 1: how much better the exam must go; less is within what chance does
WORSE = 0.25                                 # of 1: a fall on one exam task that is named (acumen's level); never refuses
ROUNDS, PATIENCE = 3, 2                      # most rounds, and rounds in a row with no gain before stopping (acumen's)
ROUND_SECONDS = 2400
MAX_RULES, MAX_RULE_CHARS = 30, 6000
START, END = "<!-- SKILLOPT-SLEEP:LEARNED START -->", "<!-- SKILLOPT-SLEEP:LEARNED END -->"
_LEARNED = re.compile(rf"\s*{START}(.*?){END}\s*", re.DOTALL)
_HEADER = re.compile(r"\A---\n.*?\n---(?:\n|\Z)", re.DOTALL)


@dataclass(frozen=True)
class Outcome:
    changed: bool
    summary: str
    cost_usd: float


@dataclass(frozen=True)
class _Lesson:
    grades: tuple[dict, dict] | None         # the original's and the best version's exam grades; None if none was kept
    rounds: list[dict]
    stop: str
    gate_original: float | None


def improve(folder: Path, tasks: SkillTasks, *, model: str, key: str, limit_usd: float, cancel: threading.Event,
            step: Callable[[str], None]) -> Outcome:
    """Rewrites SKILL.md in `folder` if SkillOpt's proposal wins. Raises BoxError when the run proves nothing."""
    skill = folder / "SKILL.md"
    if skill.is_symlink():
        raise box.BoxError("SKILL.md is a link, so this skill can't go into the sealed box")
    original = skill.read_bytes().decode("utf-8", "replace")
    job = box.BoxJob(["python", "lesson.py", model, str(ROUNDS), str(PATIENCE)], {
        **skillopt_files(tasks), "skill/SKILL.md": original.encode(),
        "lesson.py": (Path(box.__file__).parent / "lesson.py").read_bytes(),
        "rounds.py": Path(rounds.__file__).read_bytes(),
        # Nothing to learn from past chats (none are in the box), and nothing is applied without skillcheck.
        "home/.skillopt-sleep/config.json": json.dumps({"evolve_memory": False, "auto_adopt": False}).encode(),
    }, ["lesson.json", "proposal.md"], env={"HOME": f"{box.WORK}/home"},
       timeout=1200 + ROUND_SECONDS * ROUNDS, stall_timeout=900)
    step("Rehearsing for free")
    _read(box.run_job(job, key="", limit_usd=1.0, cancel=cancel, practice=True), tasks)
    step("SkillOpt is trying the tasks")
    result = box.run_job(job, key=key, limit_usd=limit_usd, cancel=cancel,
                         on_call=lambda calls, spent: step(f"{calls} AI calls, ${spent:.2f} so far"))
    lesson = _read(result, tasks)
    how = _how(lesson)
    if lesson.grades is None:
        return Outcome(False, f"{how}SkillOpt found no rule that made the answers better, so the skill is unchanged.",
                       result.spent_usd)
    grades = lesson.grades
    old, new = _average(grades[0], tasks), _average(grades[1], tasks)
    exam = sum(t.group == "exam" for t in tasks.tasks)
    score = (f"On {exam} task{'s' if exam != 1 else ''} SkillOpt had never seen, the new version averaged "
             f"{round(new * 100)} out of 100 and the old one {round(old * 100)}")
    if new - old < MARGIN:
        return Outcome(False, f"{how}{score}. That isn't clearly better, so the skill is unchanged.",
                       result.spent_usd)
    ours = original.replace("\r\n", "\n")
    try:
        rules = _rules(result.files.get("proposal.md", b"").decode("utf-8", "replace").replace("\r\n", "\n"), ours)
    except ValueError as e:
        raise result.error(f"SkillOpt's proposal was dropped: {e}") from e
    text = _with_rules(ours, rules)
    skill.write_bytes((text.replace("\n", "\r\n") if "\r\n" in original else text).encode())
    return Outcome(True, f"{how}{score}.{_worse(grades, tasks)}", result.spent_usd)


def _rules(proposal: str, original: str) -> list[str]:
    """The rules in SkillOpt's own section of its proposal. The file comes out of the box, so nothing else in it is
    used, and it must otherwise be the original: what was scored has to be what gets written."""
    # Checked before any pattern runs: searching many markers takes time that grows with the square of their number.
    if len(proposal) > len(original) + 4 * MAX_RULE_CHARS or (proposal.count(START), proposal.count(END)) != (1, 1):
        raise ValueError("it changed more than its own section")
    section, header = _LEARNED.search(proposal), _HEADER.match(original)
    if (proposal.count(START), proposal.count(END)) != (1, 1) or not section \
            or not proposal[:section.start(1)].startswith(header.group() if header else "") \
            or _without_rules(proposal) != _without_rules(original):
        raise ValueError("it changed more than its own section")
    rules: list[str] = []
    for line in section.group(1).split("\n"):
        if line.startswith("- "):
            rules.append(line[2:].strip())
        elif rules and line.startswith("  ") and line.strip():
            rules[-1] += f" {line.strip()}"
    if not rules or len(rules) > MAX_RULES or sum(map(len, rules)) > MAX_RULE_CHARS or "<!--" in "".join(rules):
        raise ValueError("its rules were missing, too long or hid text")
    return rules


def _without_rules(text: str) -> str:
    return _LEARNED.sub("\n", text).strip()


def _with_rules(original: str, rules: list[str]) -> str:
    listed = "\n".join(f"- {rule}" for rule in rules)
    return (f"{_LEARNED.sub(chr(10), original).rstrip()}\n\n{START}\n## Learned preferences & procedures\n\n"
            f"_Added by SkillOpt. It may rewrite this section, and never the text outside it._\n\n{listed}\n{END}\n")


def _read(result: box.BoxResult, tasks: SkillTasks) -> _Lesson:
    """What happened in the box: the rounds, why they stopped, and the exam grades if a version was kept."""
    if result.stopped:
        raise result.error(f"SkillOpt was stopped: {result.stopped}")
    try:
        data = box_text.json_text(result.files["lesson.json"])
        errors, proposed, grades = list(data["errors"]), data["proposed"] is True, data["grades"]
        if not errors:
            lesson = _Lesson(None, _rounds(data["rounds"]), data["stop"], _gate(data["gate_original"]))
            _agree(lesson, proposed)
            if not proposed:
                return lesson
            _average(grades["original"], tasks), _average(grades["proposal"], tasks)   # raises if incomplete
            return _Lesson((grades["original"], grades["proposal"]), lesson.rounds, lesson.stop, lesson.gate_original)
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError, RecursionError) as e:
        raise result.error("SkillOpt's run didn't finish properly") from e
    raise result.error(f"Some AI calls failed, so this run was thrown out: {str(errors[0])[:200]}")


def _gate(score: object) -> float | None:
    if score is None:
        return None
    if type(score) not in (int, float) or not 0 <= score <= 1:      # NaN fails the range check too
        raise ValueError("a gate score out of range")
    return float(score)


def _rounds(found: object) -> list[dict]:
    if not isinstance(found, list) or len(found) > ROUNDS:
        raise ValueError("too many rounds")
    checked = []
    for number, r in enumerate(found, 1):
        if type(r["round"]) is not int or r["round"] != number or type(r["kept"]) is not bool \
                or type(r["failed"]) is not bool or (r["kept"] and r["failed"]):
            raise ValueError("a round that doesn't add up")
        checked.append({"round": number, "gate": _gate(r["gate"]), "kept": r["kept"], "failed": r["failed"]})
    return checked


def _agree(lesson: _Lesson, proposed: bool) -> None:
    """The rounds must be what rounds.run could have written: the box could write anything."""
    found = lesson.rounds
    failed = [r["round"] for r in found if r["failed"]]
    best = lesson.gate_original
    for r in found:
        if r["kept"] and r["gate"] is not None:
            if best is None or r["gate"] <= best:
                raise ValueError("a kept round that was no better")
            best = r["gate"]
    wrong = (
        lesson.stop not in rounds.STOPS,
        (lesson.stop != rounds.NOTHING_TO_GAIN) != bool(found),
        lesson.gate_original is None,
        proposed != any(r["kept"] for r in found),
        failed != ([len(found)] if lesson.stop == rounds.FAILED else []),     # only the last, and only then
        lesson.stop == rounds.PERFECT and (best is None or best < 1),
    )
    if any(wrong):
        raise ValueError("rounds that don't add up")


_STOPPED = {
    rounds.MOST: "that is the most it may run",
    rounds.PATIENCE: f"{PATIENCE} rounds in a row brought no gain on the gate tasks",
    rounds.PERFECT: "a version met every check on the gate tasks",
    rounds.MONEY: "another round could have left too little of the spending limit for the exam (a higher limit in "
                  "Settings allows more)",
    rounds.FAILED: "AI calls failed in the last round, which was dropped",
}


def _how(lesson: _Lesson) -> str:
    """How the rounds went, in skillcheck's own words: nothing the box wrote is shown."""
    if lesson.stop == rounds.NOTHING_TO_GAIN:
        return "The skill already met every check on the gate tasks, so SkillOpt had nothing to gain from. "
    ran = len(lesson.rounds)
    kept = [r for r in lesson.rounds if r["kept"]]
    words = f"SkillOpt ran {ran} round{'s' if ran != 1 else ''} and stopped because {_STOPPED[lesson.stop]}. "
    if kept and kept[-1]["gate"] is not None and lesson.gate_original is not None:
        words += (f"On the gate tasks round {kept[-1]['round']}'s version averaged {round(kept[-1]['gate'] * 100)} "
                  f"and the original {round(lesson.gate_original * 100)}. ")
    return words


def _average(grades: dict[str, list[float]], tasks: SkillTasks) -> float:
    found: list[float] = []
    for task in tasks.tasks:
        if task.group == "exam":
            tries = [float(g) for g in grades[task.id]]
            if len(tries) != TRIES or not all(math.isfinite(g) and 0 <= g <= 1 for g in tries):
                raise ValueError("incomplete exam")
            found += tries
    return sum(found) / len(found)


def _worse(grades: tuple[dict, dict], tasks: SkillTasks) -> str:
    """Names each exam task the proposal made clearly worse, even when the average rose. With three tries per task
    one task's score is noisy, so this only tells; it never refuses a rewrite."""
    fell = []
    for task in tasks.tasks:
        if task.group == "exam":
            total_old, total_new = (sum(map(float, g[task.id])) for g in grades)
            old, new = total_old / TRIES, total_new / TRIES
            if total_old - total_new >= WORSE * TRIES - 1e-9:   # totals, as a mean's division blurs the boundary
                request = " ".join(task.prompt.split())
                fell.append(f"\"{request[:60]}{'…' if len(request) > 60 else ''}\" fell from {round(old * 100)} "
                            f"to {round(new * 100)}")
    if not fell:
        return ""
    return (f" {'One task' if len(fell) == 1 else f'{len(fell)} tasks'} got clearly worse, so check "
            f"{'it' if len(fell) == 1 else 'them'} before keeping this version: {'; '.join(fell)}.")
