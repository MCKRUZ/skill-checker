"""Microsoft's SkillOpt: proposes rules to add to a skill, and keeps them only if they help.

Runs only in the sealed box. It works on SKILL.md alone and judges written answers. Its own gate is one answer per
task, so a proposal must also beat the original on an exam SkillOpt never received, three answers per task."""
from __future__ import annotations

import json
import math
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .sandbox import box
from .skill_tasks import WORKER, SkillTasks, skillopt_files

TRIES = 3                                    # matches sandbox/lesson.py
MARGIN = 0.1                                 # of 1: how much better the exam must go; less is within what chance does
MAX_RULES, MAX_RULE_CHARS = 30, 6000
START, END = "<!-- SKILLOPT-SLEEP:LEARNED START -->", "<!-- SKILLOPT-SLEEP:LEARNED END -->"
_LEARNED = re.compile(rf"\s*{START}(.*?){END}\s*", re.DOTALL)
_HEADER = re.compile(r"\A---\n.*?\n---(?:\n|\Z)", re.DOTALL)


@dataclass(frozen=True)
class Outcome:
    changed: bool
    summary: str
    cost_usd: float


def improve(folder: Path, tasks: SkillTasks, *, key: str, limit_usd: float, cancel: threading.Event,
            step: Callable[[str], None]) -> Outcome:
    """Rewrites SKILL.md in `folder` if SkillOpt's proposal wins. Raises BoxError when the run proves nothing."""
    skill = folder / "SKILL.md"
    if skill.is_symlink():
        raise box.BoxError("SKILL.md is a link, so this skill can't go into the sealed box")
    original = skill.read_bytes().decode("utf-8", "replace")
    job = box.BoxJob(["python", "lesson.py", WORKER], {
        **skillopt_files(tasks), "skill/SKILL.md": original.encode(),
        "lesson.py": (Path(box.__file__).parent / "lesson.py").read_bytes(),
        # Nothing to learn from past chats (none are in the box), and nothing is applied without skillcheck.
        "home/.skillopt-sleep/config.json": json.dumps({"evolve_memory": False, "auto_adopt": False}).encode(),
    }, ["lesson.json", "proposal.md"], env={"HOME": f"{box.WORK}/home"}, timeout=3600, stall_timeout=900)
    step("Rehearsing for free")
    _read(box.run_job(job, key="", limit_usd=1.0, cancel=cancel, practice=True), tasks)
    step("SkillOpt is trying the tasks")
    result = box.run_job(job, key=key, limit_usd=limit_usd, cancel=cancel,
                         on_call=lambda calls, spent: step(f"{calls} AI calls, ${spent:.2f} so far"))
    grades = _read(result, tasks)
    if grades is None:
        return Outcome(False, "SkillOpt found no rule that made the answers better, so the skill is unchanged.",
                       result.spent_usd)
    old, new = grades
    exam = sum(t.group == "exam" for t in tasks.tasks)
    score = (f"On {exam} task{'s' if exam != 1 else ''} SkillOpt had never seen, the new version averaged "
             f"{round(new * 100)} out of 100 and the old one {round(old * 100)}")
    if new - old < MARGIN:
        return Outcome(False, f"{score}. That isn't clearly better, so the skill is unchanged.", result.spent_usd)
    ours = original.replace("\r\n", "\n")
    try:
        rules = _rules(result.files.get("proposal.md", b"").decode("utf-8", "replace").replace("\r\n", "\n"), ours)
    except ValueError as e:
        raise box.BoxError(f"SkillOpt's proposal was dropped: {e}{result.bill()}") from e
    text = _with_rules(ours, rules)
    skill.write_bytes((text.replace("\n", "\r\n") if "\r\n" in original else text).encode())
    return Outcome(True, f"{score}.", result.spent_usd)


def _rules(proposal: str, original: str) -> list[str]:
    """The rules in SkillOpt's own section of its proposal. The file comes out of the box, so nothing else in it is
    used, and it must otherwise be the original: what was scored has to be what gets written."""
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


def _read(result: box.BoxResult, tasks: SkillTasks) -> tuple[float, float] | None:
    """The exam averages of the original and the proposal, or None if nothing was proposed."""
    if result.stopped:
        raise box.BoxError(f"SkillOpt was stopped: {result.stopped}{result.bill()}")
    try:
        data = json.loads(result.files["lesson.json"])
        if data["learn_rc"] != 0 or data["reports"] != 1:
            raise ValueError("no finished run")
        errors, proposed, grades = list(data["errors"]), data["proposed"] is True, data["grades"]
        if not errors and proposed:
            return _average(grades["original"], tasks), _average(grades["proposal"], tasks)
    except (KeyError, ValueError, TypeError, AttributeError) as e:
        raise box.BoxError(f"SkillOpt's run didn't finish properly{result.bill()}") from e
    if errors:
        raise box.BoxError(f"Some AI calls failed, so this run was thrown out: {str(errors[0])[:200]}{result.bill()}")
    return None


def _average(grades: dict[str, list[float]], tasks: SkillTasks) -> float:
    found: list[float] = []
    for task in tasks.tasks:
        if task.group == "exam":
            tries = [float(g) for g in grades[task.id]]
            if len(tries) != TRIES or not all(math.isfinite(g) and 0 <= g <= 1 for g in tries):
                raise ValueError("incomplete exam")
            found += tries
    return sum(found) / len(found)
