"""Process helpers: find tool executables, run them with timeouts, read JSON."""
from __future__ import annotations

import configparser
import functools
import json
import os
import re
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


# ---------------------------------------------------------------- uv tool launchers
# On Windows uv puts every tool behind a small unsigned .exe launcher. Antivirus can hold such launchers at
# process start indefinitely (seen with Avast: one thread stuck "Initialized", 0 CPU), while the tool's own
# python.exe runs normally. So uv tools are run through their environment's interpreter instead.
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")


def _uv_tool_dirs() -> list[Path]:
    dirs = []
    if os.environ.get("UV_TOOL_DIR"):
        dirs.append(Path(os.environ["UV_TOOL_DIR"]))
    if os.name == "nt":
        dirs.append(Path(os.environ.get("APPDATA", "")) / "uv" / "tools")
    else:
        dirs.append(Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "uv" / "tools")
    return [d for d in dirs if d.is_dir()]


@functools.lru_cache(maxsize=1)
def _entry_points() -> dict[str, tuple[str, str, str]]:
    """console-script name (lower case) -> (environment python, module, attribute), for every uv tool."""
    found: dict[str, tuple[str, str, str]] = {}
    for tools in _uv_tool_dirs():
        for env in sorted(p for p in tools.iterdir() if p.is_dir()):
            py = env / "Scripts" / "python.exe" if os.name == "nt" else env / "bin" / "python"
            if not py.is_file():
                continue
            for ep_file in sorted(env.glob("[Ll]ib/**/site-packages/*.dist-info/entry_points.txt")):
                cp = configparser.ConfigParser()
                try:
                    cp.read(ep_file, encoding="utf-8")
                except configparser.Error:
                    continue
                if not cp.has_section("console_scripts"):
                    continue
                for name, target in cp.items("console_scripts"):
                    mod, _, attr = target.partition(":")
                    attr = attr.split("[")[0].strip()          # drop "[extra]" markers
                    mod = mod.strip()
                    if _IDENT.match(mod) and _IDENT.match(attr):
                        found.setdefault(name.lower(), (str(py), mod, attr))
    return found


def _bootstrap(module: str, attr: str) -> str:
    """A `python -c` program that behaves like the console script: argv[0] is the script name and the entry
    point's return value is the exit code."""
    head, _, rest = attr.partition(".")
    tail = f".{rest}" if rest else ""
    return (f"import sys\nsys.argv = sys.argv[1:]\nfrom {module} import {head} as _entry\n"
            f"sys.exit(_entry{tail}())\n")


def direct_command(cmd: list[str]) -> list[str]:
    """If cmd[0] is a uv tool's launcher, run the tool through its environment's python instead."""
    if not cmd:
        return cmd
    name = Path(cmd[0]).name.lower().removesuffix(".exe")
    hit = _entry_points().get(name)
    if not hit:
        return cmd
    py, module, attr = hit
    return [py, "-c", _bootstrap(module, attr), name, *cmd[1:]]


def write_shims(folder: Path, entry_points: dict[str, tuple[str, str, str]]) -> None:
    """One `<tool>.cmd` per uv tool that runs it through its environment's python. Tools that start other tools
    (SkillEvaluator runs `skillspector`) find these first on PATH instead of the launchers."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, (py, module, attr) in entry_points.items():
        head, _, rest = attr.partition(".")
        tail = f".{rest}" if rest else ""
        # Drop the shim folder from sys.path first, or `import <tool>` would load this shim instead of the tool.
        script = (f"import sys\ndel sys.path[0]\nsys.argv[0] = {name!r}\nfrom {module} import {head} as _entry\n"
                  f"sys.exit(_entry{tail}())\n")
        batch = f'@echo off\r\n"{py}" "%~dp0{name}.py" %*\r\n'
        for path, text in ((folder / f"{name}.py", script), (folder / f"{name}.cmd", batch)):
            if not path.is_file() or path.read_text(encoding="utf-8") != text:
                path.write_text(text, encoding="utf-8", newline="")


@functools.lru_cache(maxsize=1)
def shim_dir() -> Path | None:
    """The shim folder, (re)written on first use; None when there's nothing to shim."""
    eps = _entry_points()
    if not eps:
        return None
    home = Path(os.environ.get("SKILLCHECK_HOME") or Path.home() / ".skillcheck").expanduser()
    folder = home / "shims"
    write_shims(folder, eps)
    return folder


def refresh_tools() -> None:
    """Forget cached tool locations (after installing a tool)."""
    _entry_points.cache_clear()
    shim_dir.cache_clear()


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
    if os.name == "nt":
        cmd = direct_command(cmd)
        shims = shim_dir()
        if shims:
            full_env["PATH"] = str(shims) + os.pathsep + full_env.get("PATH", "")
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
