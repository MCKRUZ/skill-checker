"""Starts a tool inside the sealed box. Runs in the work container, standard library only.

Reads one JSON object on stdin: {"files": {path: base64}, "command": [...], "outputs": [paths], "timeout": seconds}.
Writes the files, runs the command with its output sent to stderr, then prints one JSON line on stdout with the exit
code and the named result files. Going through stdin and stdout means no folder is ever shared with the host."""
from __future__ import annotations

import base64
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

WORK = Path("/tmp/work")
MAX_OUTPUT = 8 * 1024 * 1024


def collect(outputs: list[str]) -> dict[str, str]:
    """The result files that exist, newest match first for a pattern. Links are skipped, and so is anything big."""
    found = {}
    for pattern in outputs:
        matches = [p for p in WORK.glob(pattern) if p.is_file() and not p.is_symlink()]
        for p in sorted(matches, key=lambda p: p.stat().st_mtime, reverse=True)[:1]:
            if p.stat().st_size <= MAX_OUTPUT:
                found[pattern] = base64.b64encode(p.read_bytes()).decode()
    return found


def main() -> None:
    job = json.loads(sys.stdin.readline())
    for name, data in job["files"].items():
        path = WORK / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(data))
    Path(os.environ["HOME"]).mkdir(parents=True, exist_ok=True)
    timed_out = False
    tool = subprocess.Popen(job["command"], cwd=WORK, stdin=subprocess.DEVNULL, stdout=sys.stderr,
                            start_new_session=True)
    try:
        code = tool.wait(job["timeout"])
    except subprocess.TimeoutExpired:
        timed_out, code = True, -1
        os.killpg(tool.pid, signal.SIGKILL)
    print(json.dumps({"rc": code, "timed_out": timed_out, "outputs": collect(job["outputs"])}), flush=True)


if __name__ == "__main__":
    main()
