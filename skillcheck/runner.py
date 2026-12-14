"""Process helpers: find tool executables, run them with timeouts, read JSON."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

# Child processes never get a console window: the desktop app has none, so each would pop one up.
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

# Extra places uv / pipx / go put executables, so tools are found even when the
# user's PATH has not been refreshed after installing them.
_EXTRA_BIN_DIRS = [
    Path.home() / ".local" / "bin",
    Path.home() / "go" / "bin",
    Path.home() / ".cargo" / "bin",
    Path(os.environ.get("APPDATA", "")) / "Python" / "Scripts" if os.name == "nt" else Path("/nonexistent"),
]
if os.environ.get("SKILLCHECK_TOOL_PATH"):
    _EXTRA_BIN_DIRS = [Path(p) for p in os.environ["SKILLCHECK_TOOL_PATH"].split(os.pathsep)] + _EXTRA_BIN_DIRS


def which(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    exts = [".exe", ".cmd", ".bat", ""] if os.name == "nt" else [""]
    for d in _EXTRA_BIN_DIRS:
        for ext in exts:
            p = d / f"{name}{ext}"
            if p.is_file() and os.access(p, os.X_OK):
                return str(p)
    return None


@dataclass
class ProcResult:
    rc: int
    stdout: str
    stderr: str
    duration: float
    timed_out: bool = False


def run(cmd: list[str], timeout: int = 300, cwd: str | None = None, env: dict | None = None) -> ProcResult:
    start = time.time()
    full_env = dict(os.environ)
    full_env.update({"NO_COLOR": "1", "PYTHONIOENCODING": "utf-8", "TERM": "dumb", "COLUMNS": "200"})
    if env:
        full_env.update(env)
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, cwd=cwd, env=full_env, stdin=subprocess.DEVNULL,
                           creationflags=NO_WINDOW)
        return ProcResult(p.returncode, p.stdout or "", p.stderr or "", time.time() - start)
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        return ProcResult(-1, out, f"timed out after {timeout}s", time.time() - start, timed_out=True)
    except FileNotFoundError as e:
        return ProcResult(-2, "", str(e), time.time() - start)


def load_json(text_or_path: str | Path) -> object | None:
    try:
        if isinstance(text_or_path, Path) or (isinstance(text_or_path, str) and len(text_or_path) < 1024
                                              and os.path.isfile(text_or_path)):
            text = Path(text_or_path).read_text(encoding="utf-8", errors="replace")
        else:
            text = str(text_or_path)
        text = text.strip()
        if not text:
            return None
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            # Some tools print a banner before the JSON - find the first { or [.
            for opener in ("{", "["):
                i = text.find(opener)
                if i >= 0:
                    try:
                        return json.loads(text[i:])
                    except json.JSONDecodeError:
                        continue
            return None
    except OSError:
        return None


def short_err(res: ProcResult, limit: int = 400) -> str:
    text = (res.stderr or res.stdout or "").strip()
    lines = [ln for ln in text.splitlines() if ln.strip()]
    tail = "\n".join(lines[-6:])
    return tail[-limit:] if tail else f"exit code {res.rc}"


def docker_available() -> bool:
    d = which("docker")
    if not d:
        return False
    return run([d, "info", "--format", "{{.ServerVersion}}"], timeout=20).rc == 0


PY = sys.executable
