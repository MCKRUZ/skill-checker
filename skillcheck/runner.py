"""Process helpers: find tool executables, run them with timeouts, read JSON."""
from __future__ import annotations

import configparser
import contextlib
import functools
import json
import os
import stat
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Generator

from . import launch_guard
from .claude_cli import failure_reason, without_warnings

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
# python.exe runs normally. So uv tools are run through their environment's interpreter instead, with launch_guard in
# it so that they start no launcher either.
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
    return (launch_guard.PREAMBLE + f"sys.argv = sys.argv[1:]\nfrom {module} import {head} as _entry\n"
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
        script = ("import sys\ndel sys.path[0]\n" + launch_guard.PREAMBLE + f"sys.argv[0] = {name!r}\nfrom {module} import {head} as _entry\n"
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
    cancelled: bool = False
    stalled: bool = False      # killed for printing nothing for its stall limit (see stream)


def _prepare(cmd: list[str], env: dict | None, shims: bool = True) -> tuple[list[str], dict]:
    """The command and environment a child starts with. `shims` puts the batch-file shims first on PATH, for
    tools that start other tools by name. A tool behind a launcher runs through its python instead."""
    full_env = dict(os.environ)
    full_env.update({"NO_COLOR": "1", "PYTHONIOENCODING": "utf-8", "TERM": "dumb", "COLUMNS": "200"})
    for key, value in (env or {}).items():
        if value is None:
            full_env.pop(key, None)
        else:
            full_env[key] = value
    if os.name == "nt":
        cmd = launch_guard.redirect(direct_command(cmd))
        folder = shim_dir() if shims else None
        if folder:
            full_env["PATH"] = str(folder) + os.pathsep + full_env.get("PATH", "")
    return cmd, full_env


# cmd.exe syntax. Windows runs .cmd/.bat files through cmd.exe, which acts on these even inside quoted
# arguments, and arguments often carry skill paths and names chosen by whoever wrote the skill.
_CMD_SYNTAX = set('&|<>^%!"\r\n')


_IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003  # a junction


def has_cmd_syntax(text: str) -> bool:
    return bool(_CMD_SYNTAX.intersection(text))


def is_link(p: Path) -> bool:
    """A symlink or a Windows junction: either can point anywhere on the machine. (OneDrive placeholders are
    reparse points too, but not links, so the junction tag is checked rather than the reparse attribute.)"""
    if p.is_symlink():
        return True
    try:
        return getattr(os.lstat(p), "st_reparse_tag", 0) == _IO_REPARSE_TAG_MOUNT_POINT
    except OSError:
        return False


def remove_tree(folder: str | Path) -> bool:
    """Delete a folder and everything in it, read-only files included, and say whether it is gone. Git marks its
    pack files read-only and copies keep the flag; shutil.rmtree(ignore_errors=True) skips those on Windows without
    a word. A link is removed itself, never followed."""
    def writable_then_retry(func, path, _exc):
        # Only a file or folder delete is retried: on Linux and macOS rmtree also reports os.open and os.close,
        # which take more than a path. A link's flag is left alone, since chmod would change its target.
        if func not in (os.unlink, os.remove, os.rmdir) or is_link(Path(path)):
            return                                     # the check below reports it
        try:
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
            func(path)
        except OSError:
            pass

    path = Path(folder)
    if is_link(path):
        try:
            path.unlink() if path.is_symlink() else os.rmdir(path)
        except OSError:
            pass
    elif path.exists():
        if sys.version_info >= (3, 12):
            shutil.rmtree(path, onexc=writable_then_retry)
        else:
            shutil.rmtree(path, onerror=writable_then_retry)
    return not os.path.lexists(path)


def tree_has_cmd_syntax(folder: str | Path) -> bool:
    """Whether the folder's path, or the name of anything inside it, contains cmd.exe syntax. Links are not
    followed."""
    root = Path(folder)
    if has_cmd_syntax(str(root)):
        return True
    pending = [root]
    while pending:
        try:
            entries = list(pending.pop().iterdir())
        except OSError:
            continue
        for e in entries:
            if has_cmd_syntax(e.name):
                return True
            if e.is_dir() and not is_link(e):
                pending.append(e)
    return False


def _refusal(cmd: list[str]) -> str | None:
    """Why `cmd` must not run: it would start a tool's launcher, or hand cmd.exe syntax to a batch file. Otherwise
    None."""
    if os.name != "nt" or not cmd:
        return None
    if launcher := launch_guard.refusal(cmd[0]):
        return launcher
    if not cmd[0].lower().endswith((".cmd", ".bat")):
        return None
    for arg in cmd[1:]:
        bad = sorted(_CMD_SYNTAX.intersection(arg))
        if bad:
            return (f"Not run: {Path(cmd[0]).name} is a batch file, and cmd.exe would treat {''.join(bad)!r} in "
                    f"an argument as a command ({arg[:120]})")
    return None


# Every child still running, so the engine can end them all when the app closes. A scanner started with run()
# can't see a job's cancel, and some run for an hour.
_children: set[subprocess.Popen] = set()
_children_lock = threading.Lock()


def _track(p: subprocess.Popen) -> None:
    with _children_lock:
        _children.add(p)


def _untrack(p: subprocess.Popen) -> None:
    with _children_lock:
        _children.discard(p)


def running_children() -> list[int]:
    """Process ids of the children this engine started that are still running."""
    with _children_lock:
        return [p.pid for p in _children if p.poll() is None]


def stop_all_children() -> None:
    """End every child this engine started, with everything each one started in turn."""
    with _children_lock:
        children = list(_children)
    for p in children:
        _kill_tree(p)


def run(cmd: list[str], timeout: int = 300, cwd: str | None = None, env: dict | None = None,
        shims: bool = True) -> ProcResult:
    """Run a tool to completion. `env` values of None remove that variable from the child's environment."""
    start = time.time()
    cmd, full_env = _prepare(cmd, env, shims)
    refusal = _refusal(cmd)
    if refusal:
        return ProcResult(-3, "", refusal, 0.0)
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                             text=True, encoding="utf-8", errors="replace", cwd=cwd, env=full_env,
                             creationflags=NO_WINDOW, start_new_session=os.name != "nt")
    except FileNotFoundError as e:
        return ProcResult(-2, "", str(e), time.time() - start)
    _track(p)
    try:
        try:
            out, err = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_tree(p)
            out, _err = _drain(p)
            return ProcResult(-1, out, f"timed out after {timeout}s", time.time() - start, timed_out=True)
        except BaseException:
            _kill_tree(p)               # as subprocess.run does: never leave a child running untracked
            raise
        return ProcResult(p.returncode, out or "", err or "", time.time() - start)
    finally:
        _untrack(p)


@contextlib.contextmanager
def conversation(cmd: list[str], *, cwd: str | None = None,
                 env: dict | None = None) -> Generator[subprocess.Popen, None, None]:
    """Start a child that talks over its stdin and stdout (a server speaking a protocol), with binary pipes and no
    window. It is tracked like run()'s children, and it and everything it started are killed when the block ends.
    `cmd[0]` is looked up on the child's PATH, so `npx` finds `npx.cmd`. Raises OSError if it can't start."""
    cmd, full_env = _prepare(cmd, env, shims=False)
    cmd = launch_guard.redirect([shutil.which(cmd[0], path=full_env.get("PATH")) or cmd[0], *cmd[1:]])
    refusal = _refusal(cmd)
    if refusal:
        raise PermissionError(refusal)
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd,
                         env=full_env, creationflags=NO_WINDOW, start_new_session=os.name != "nt")
    _track(p)
    try:
        yield p
    finally:
        _kill_tree(p)
        _untrack(p)
        for pipe in (p.stdin, p.stdout, p.stderr):
            if pipe:
                pipe.close()


def _drain(p: subprocess.Popen) -> tuple[str, str]:
    """What a killed child printed before it died."""
    try:
        out, err = p.communicate(timeout=10)
        return out or "", err or ""
    except (subprocess.TimeoutExpired, ValueError, OSError):
        return "", ""


def _kill_tree(p: subprocess.Popen) -> None:
    """Kill a child and everything it started (makers spawn their own helpers)."""
    if p.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True,
                       creationflags=NO_WINDOW, check=False)
    else:
        try:
            os.killpg(p.pid, 9)
        except OSError:
            pass
    try:
        p.wait(10)
    except subprocess.TimeoutExpired:
        p.kill()


def stream(cmd: list[str], *, input_text: str = "", timeout: int = 900, cwd: str | None = None,
           env: dict | None = None, shims: bool = True, cancel: threading.Event | None = None,
           on_line: Callable[[str], None] | None = None, stall_timeout: float | None = None,
           max_output: int | None = None, alive: Callable[[], float] | None = None) -> ProcResult:
    """Run a long child process: write `input_text` to its stdin, hand each stdout line to `on_line` as it
    arrives, and kill the whole process tree on timeout, when `cancel` is set, when it shows no sign of life for
    `stall_timeout` seconds, or when what it printed would take more than `max_output` to keep. A line on stdout or
    stderr is a sign of life, and so is the time `alive` returns: when the child was last seen working elsewhere."""
    start = time.time()
    cmd, full_env = _prepare(cmd, env, shims)
    refusal = _refusal(cmd)
    if refusal:
        return ProcResult(-3, "", refusal, 0.0)
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, encoding="utf-8", errors="replace", cwd=cwd, env=full_env,
                             creationflags=NO_WINDOW, start_new_session=os.name != "nt")
    except OSError as e:
        return ProcResult(-2, "", str(e), time.time() - start)
    _track(p)
    try:
        return _follow(p, start, input_text, timeout, cancel, on_line, stall_timeout, max_output, alive)
    finally:
        _untrack(p)


def _follow(p: subprocess.Popen, start: float, input_text: str, timeout: int, cancel: threading.Event | None,
            on_line: Callable[[str], None] | None, stall_timeout: float | None = None,
            max_output: int | None = None, alive: Callable[[], float] | None = None) -> ProcResult:
    pin, pout, perr = p.stdin, p.stdout, p.stderr
    assert pin is not None and pout is not None and perr is not None
    out: list[str] = []
    err: list[str] = []
    heard = [time.time()]        # when the child last printed anything
    printed = [0, 0]             # what keeping stdout and stderr takes: characters, and a cost for each line
    flooded = threading.Event()
    # With a limit, a line is read in pieces, since one endless line would otherwise be held whole.
    piece = -1 if max_output is None else 65536

    def feed() -> None:
        try:
            pin.write(input_text)
            pin.close()
        except OSError:
            pass  # the child exited before reading its input; its exit code says why

    def too_much(which: int, line: str) -> bool:
        """Counts a line, and says whether to stop reading. An empty line still takes about 60 bytes to keep."""
        heard[0] = time.time()
        printed[which] += len(line) + 60
        if max_output is not None and sum(printed) > max_output:
            flooded.set()
        return flooded.is_set()

    def read_out() -> None:
        while line := pout.readline(piece):
            if too_much(0, line):
                return
            out.append(line)
            if on_line:
                on_line(line.rstrip("\r\n"))

    def read_err() -> None:
        while line := perr.readline(piece):
            if too_much(1, line):
                return
            err.append(line)

    threads = [threading.Thread(target=f, daemon=True) for f in (feed, read_out, read_err)]
    for t in threads:
        t.start()
    timed_out = cancelled = stalled = False
    while p.poll() is None:
        if cancel is not None and cancel.wait(0.25):
            cancelled = True
        elif cancel is None:
            time.sleep(0.25)
        if time.time() - start > timeout:
            timed_out = True
        elif stall_timeout is not None and time.time() - max(heard[0], alive() if alive else 0.0) > stall_timeout:
            stalled = True
        if cancelled or timed_out or stalled or flooded.is_set():
            _kill_tree(p)
            break
    for t in threads:
        t.join(5)
    for f in (pout, perr):
        f.close()
    stderr = "".join(err) + (f"\ntimed out after {timeout}s" if timed_out else "")
    stderr += f"\nno output for {stall_timeout:g}s" if stalled and stall_timeout is not None else ""
    stderr += "\nstopped after printing too much" if flooded.is_set() else ""
    rc = -1 if timed_out or cancelled or stalled or flooded.is_set() else p.returncode
    return ProcResult(rc, "".join(out), stderr, time.time() - start, timed_out=timed_out, cancelled=cancelled,
                      stalled=stalled)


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
    text = (failure_reason(res.stdout) or without_warnings(res.stderr).strip() or res.stdout or res.stderr).strip()
    lines = [ln for ln in text.splitlines() if ln.strip()]
    tail = "\n".join(lines[-6:])
    return tail[-limit:] if tail else f"exit code {res.rc}"


PY = sys.executable
