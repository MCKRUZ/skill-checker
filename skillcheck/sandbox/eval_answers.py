"""Runs only in the sealed box: `claude plugin eval` with its temporary folders kept, then each run's final answer,
taken from its transcript, into answers.json. Otherwise the eval deletes the transcripts when it ends, and its results
keep only what each judge was shown of an answer.

    python eval_answers.py claude plugin eval ... --json results.json

answers.json: {"<case>": {"<arm>": {"text": "<final answer>", "clipped": <bool>}}}, each answer cut to FULL bytes of
JSON and `clipped` where that took its end. A run with no transcript or no final answer is left out. Anything that goes
wrong here leaves the eval's own results as they are.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

FULL = 64 * 1024                       # matches skillcheck.waza.FULL
RESULTS, ANSWERS = Path("results.json"), Path("answers.json")


def final_answer(trace: Path) -> str | None:
    """The last "result" event's answer: Claude Code writes one when a run ends."""
    found = None
    with trace.open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and event.get("type") == "result" and isinstance(event.get("result"), str):
                found = event["result"]
    return found


def cut(text: str) -> dict:
    kept = text
    while len(json.dumps(kept).encode()) > FULL:
        kept = kept[:len(kept) * 9 // 10]
    return {"text": kept, "clipped": len(kept) < len(text)}


def collect() -> dict[str, dict[str, dict]]:
    found: dict[str, dict[str, dict]] = {}
    for case in json.loads(RESULTS.read_text(encoding="utf-8")).get("cases") or []:
        for arm, runs in (case.get("arms") or {}).items():
            path = runs[0].get("tracePath") if runs else None
            if isinstance(path, str) and Path(path).is_file():
                answer = final_answer(Path(path))
                if answer is not None:
                    found.setdefault(str(case.get("name")), {})[str(arm)] = cut(answer)
    return found


def main(argv: list[str]) -> int:
    code = subprocess.run([*argv, "--keep-temp"]).returncode
    try:
        ANSWERS.write_text(json.dumps(collect()), encoding="utf-8")
    except Exception as e:            # results.json is the box's own file: any shape may turn up, and none may cost the run
        print(f"skillcheck: whole answers not kept: {e}", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
