"""SkillOpt's rounds, run by lesson.py inside the sealed box. Standard library only: the box copies this file in.

Each round SkillOpt starts from the best version so far. Its own gate answers each gate task once, so skillcheck
scores every proposal again on the gate tasks, three tries each, and keeps it only if it beats the best so far. The
rounds stop at the most allowed, once they stop helping, once a version meets every gate check, or when another round
could leave too little of the spending limit for the exam, which is what decides.

`improvement_anchor` and `patience_exhausted` are adapted from acumen (https://github.com/scverse/acumen,
src/acumen/training.py), MIT License, Copyright (c) 2025 scverse."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Protocol

SPENT_PATH = "/skillcheck/spent"           # the relay's answer to what this run has spent (relay.py)
MARGIN = 1.25                              # a step can cost more than the last one like it did
# Why the rounds stopped. skillcheck words each one itself, so nothing the box writes is shown.
MOST, PATIENCE, PERFECT, MONEY, FAILED, NOTHING_TO_GAIN = (
    "most", "patience", "perfect", "money", "failed", "nothing_to_gain")
STOPS = frozenset({MOST, PATIENCE, PERFECT, MONEY, FAILED, NOTHING_TO_GAIN})


class RoundFailed(Exception):
    """AI calls failed, so what the round or the gate found can't be trusted."""


def _missing(score: float | None) -> bool:
    return score is None or math.isnan(score)


def improvement_anchor(scores: list[float], min_delta: float = 0.0) -> int | None:
    """Index of the last gain bigger than `min_delta` over the score before it that counted, or None if none is
    scored. Small gains don't move it, but gains that add up to more than `min_delta` do."""
    anchor: int | None = None
    for index, score in enumerate(scores):
        if _missing(score):
            continue
        if anchor is None or score - scores[anchor] > min_delta + 1e-9:
            anchor = index
    return anchor


def patience_exhausted(scores: list[float], patience: int, min_delta: float = 0.0) -> bool:
    """Whether `patience` scores have passed since the last gain that counted. A missing score still counts."""
    anchor = improvement_anchor(scores, min_delta)
    return anchor is not None and (len(scores) - 1) - anchor >= patience


class Money(Protocol):
    gate_cost: float
    round_cost: float

    def spent(self) -> float | None: ...

    def afford(self, step: str) -> bool: ...


class Budget:
    """Keeps enough of the spending limit for the exam: the original and the best version sit it, three tries a task,
    so it costs what sitting the gate cost, scaled by how many tasks each has, twice."""

    def __init__(self, read: Callable[[], tuple[float, float] | None], *, gate_tasks: int, exam_tasks: int) -> None:
        self._read, self._exam = read, 2 * exam_tasks / max(gate_tasks, 1)
        self.gate_cost = self.round_cost = 0.0

    def spent(self) -> float | None:
        seen = self._read()
        return None if seen is None else seen[0]

    def afford(self, step: str) -> bool:
        """Whether the next round, or the next gate sitting, still leaves enough for the exam."""
        seen = self._read()
        if seen is None:
            return False
        spent, limit = seen
        step_cost = self.round_cost if step == "round" else self.gate_cost
        return spent + (self.gate_cost * self._exam + step_cost) * MARGIN <= limit


@dataclass
class Result:
    best: str | None                       # the version to examine against the original, or None if none was kept
    stop: str
    gate_original: float | None
    rounds: list[dict] = field(default_factory=list)


def _since(money: Money, start: float | None) -> float:
    now = money.spent()
    return 0.0 if start is None or now is None else now - start


def run(original: str, *, learn: Callable[[str], str | None], score: Callable[[str], float], budget: Money,
        most: int, patience: int) -> Result:
    """Runs up to `most` rounds. RoundFailed before any version is kept ends the run, as it always has; after one is,
    the failed round is dropped and the best so far still sits the exam."""
    start = budget.spent()
    first = score(original)
    budget.gate_cost = _since(budget, start)
    out = Result(None, MOST, first)
    if first >= 1:
        out.stop = NOTHING_TO_GAIN
        return out
    scores, best_score, base = [first], first, original
    for number in range(1, most + 1):
        if number > 1 and not budget.afford("round"):
            out.stop = MONEY
            break
        start = budget.spent()
        try:
            proposal = learn(base)
            gate = score(proposal) if proposal is not None and budget.afford("gate") else None
        except RoundFailed:
            if out.best is None:
                raise
            out.rounds.append({"round": number, "gate": None, "kept": False, "failed": True})
            out.stop = FAILED
            break
        budget.round_cost = _since(budget, start)
        if proposal is None:
            scores.append(math.nan)
            out.rounds.append({"round": number, "gate": None, "kept": False, "failed": False})
        elif gate is None:
            # Too dear to score on the gate: the first proposal still sits the exam, as a single round always did.
            kept = out.best is None
            if kept:
                out.best = proposal
            out.rounds.append({"round": number, "gate": None, "kept": kept, "failed": False})
            out.stop = MONEY
            break
        else:
            kept = gate > best_score
            scores.append(gate)
            out.rounds.append({"round": number, "gate": gate, "kept": kept, "failed": False})
            if kept:
                out.best, best_score, base = proposal, gate, proposal
        if best_score >= 1:
            out.stop = PERFECT
            break
        if patience_exhausted(scores, patience):
            out.stop = PATIENCE
            break
    return out
