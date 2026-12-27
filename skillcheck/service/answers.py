"""Whole answers from a test run. The run's result keeps the first part of each answer (waza.KEEP characters), so the
Test tab's list of runs stays small enough to come through Avast's ~255 KB cut on local replies. An answer longer than
that is kept whole in its own row and read one at a time (`trials.answer`)."""
from __future__ import annotations

import json

from ..waza import KEEP

FULL = 64 * 1024                             # bytes one answer may take once written as JSON
HALVES = ("with", "without")


def split(run_id: str, result: dict) -> tuple[dict, list[dict]]:
    """The result with each long answer cut to KEEP and marked `cut`, and a row for each whole one. An answer too long
    even for its row is marked `clipped`: the row lacks its end. The tool's reader may have marked it so already."""
    rows: list[dict] = []
    tasks = []
    for task in result.get("tasks") or []:
        task = dict(task)
        for half in HALVES:
            answer = task[half].get("answer") or ""
            if len(answer) > KEEP:
                kept = _cap(answer)
                rows.append({"id": f"{run_id}:{task['id']}:{half}", "run_id": run_id, "task_id": task["id"],
                             "half": half, "text": kept})
                clipped = {"clipped": True} if len(kept) < len(answer) else {}
                task[half] = {**task[half], "answer": answer[:KEEP], "cut": True, **clipped}
        tasks.append(task)
    return ({**result, "tasks": tasks} if rows else result), rows


def _cap(text: str) -> str:
    """As much of `text` as fits in FULL bytes of JSON: an escaped character can take six."""
    text = text[:FULL]
    while len(json.dumps(text, ensure_ascii=False).encode("utf-8")) > FULL:
        text = text[:int(len(text) * 0.9)]
    return text
