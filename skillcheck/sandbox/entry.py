"""Starts a tool inside the sealed box. Runs in the work container, standard library only.

Reads one JSON object on stdin: {"files": {path: base64}, "command": [...], "outputs": [paths], "timeout": seconds}.
Writes the files, runs the command with its output sent to stderr, then prints one JSON line on stdout with the exit
code and the named result files. Going through stdin and stdout means no folder is ever shared with the host.

It is the container's first process, so nothing the tool starts can kill it, and it shuts the others out of its own
pipes, so nothing they print can pass for its answer. The result files are another matter: the tool's agent runs as
the same user as the tool, so a skill set on cheating could change its own score. Treat a score as information."""
from __future__ import annotations

import base64
import ctypes
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

WORK = Path("/tmp/work")
MAX_OUTPUT = 8 * 1024 * 1024
PR_SET_DUMPABLE = 4


def collect(outputs: list[str]) -> dict[str, str]:
    """The result files that exist, newest match first for a pattern. Links are skipped, and so is anything big."""
    found = {}
    for pattern in outputs:
        matches = [p for p in WORK.glob(pattern) if p.is_file() and not p.is_symlink()]
        for p in sorted(matches, key=lambda p: p.stat().st_mtime, reverse=True)[:1]:
            if p.stat().st_size <= MAX_OUTPUT:
                found[pattern] = base64.b64encode(p.read_bytes()).decode()
    return found


def run_tool(command: list[str], timeout: float) -> tuple[int, bool]:
    """The tool's exit code and whether it ran out of time. Everything it started is gone afterwards."""
    tool = subprocess.Popen(command, cwd=WORK, stdin=subprocess.DEVNULL, stdout=sys.stderr, start_new_session=True)
    deadline, code = time.monotonic() + timeout, None
    while code is None and time.monotonic() < deadline:
        pid, status = os.waitpid(-1, os.WNOHANG)            # any child: the first process also buries the orphans
        if pid == tool.pid:
            code = os.waitstatus_to_exitcode(status)
        elif not pid:
            time.sleep(0.1)
    try:
        os.kill(-1, signal.SIGKILL)                         # every other process in the box, so no result changes now
    except ProcessLookupError:
        pass                                                # the tool left none behind
    return (-1, True) if code is None else (code, False)


def main() -> None:
    if ctypes.CDLL(None, use_errno=True).prctl(PR_SET_DUMPABLE, 0, 0, 0, 0):
        sys.exit("the box's starter couldn't protect itself")
    job = json.loads(sys.stdin.readline())
    for name, data in job["files"].items():
        path = WORK / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(data))
    Path(os.environ["HOME"]).mkdir(parents=True, exist_ok=True)
    code, timed_out = run_tool(job["command"], job["timeout"])
    print(json.dumps({"rc": code, "timed_out": timed_out, "outputs": collect(job["outputs"])}), flush=True)


if __name__ == "__main__":
    main()
