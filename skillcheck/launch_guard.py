"""Keeps Python tools' .exe launchers from ever being started on Windows.

uv and pip put each tool behind a small unsigned .exe whose only job is to run a python on the script packed inside it.
Avast sandboxes such files at start, and a scan that gets stuck can freeze the whole machine (harbor.exe, twice on
2026-12-18), so no timeout helps: the launcher must not start at all. Running its script with its own python does the
same work, and that python is never sandboxed.

`redirect` rewrites one command. `install` makes the running python do that for every program it starts, pass the
guard on to them, and refuse any launcher start it can't rewrite. Tools load this file by path into their own python
(see PREAMBLE), so it imports only the standard library and nothing from skillcheck.
"""
from __future__ import annotations

import ntpath
import os
import re
import shutil
import subprocess
import sys
import zipfile

_MAX_LAUNCHER_BYTES = 2_000_000      # launchers are about 50 KB; real programs needn't be opened to be ruled out
_SHELL_TOKEN = re.compile(r'"[^"]*"|[&|()]+|[^\s"&|()]+')

# Start of a `python -c` program: installs the guard, and drops the current folder from the import path. A launcher
# never has it there, and that folder can be a skill someone else wrote.
PREAMBLE = f"""import sys
if sys.path[:1] == ['']:
    del sys.path[0]
import importlib.util as _util
_spec = _util.spec_from_file_location('skillcheck_launch_guard', {os.path.abspath(__file__)!r})
_guard = _util.module_from_spec(_spec)
_spec.loader.exec_module(_guard)
_guard.install()
"""
_RUN_LAUNCHER = PREAMBLE + "import runpy\nsys.argv = sys.argv[1:]\nrunpy.run_path(sys.argv[0], run_name='__main__')\n"


def _launcher(program: str) -> tuple[str, str] | None:
    """(launcher file, the python it runs or "") when `program` is a launcher, else None."""
    path = program if ntpath.splitext(program)[1] else program + ".exe"
    if not path.lower().endswith(".exe"):
        return None
    try:
        if os.path.getsize(path) > _MAX_LAUNCHER_BYTES:
            return None
        with zipfile.ZipFile(path) as z:
            first_line = z.read("__main__.py").split(b"\n", 1)[0].decode("utf-8", "replace").strip()
    except (OSError, KeyError, zipfile.BadZipFile):
        return None
    folder = os.path.dirname(os.path.abspath(path))
    named = first_line[2:].strip().strip('"') if first_line.startswith("#!") else "python.exe"
    python = os.path.join(folder, named)               # an absolute `named` wins
    return path, python if os.path.isfile(python) else ""


def _find(program: str) -> str:
    """The file Windows would start for `program`: a bare name is looked up as an .exe, never as a .cmd."""
    if os.path.dirname(program):
        return program
    name = program if ntpath.splitext(program)[1] else program + ".exe"
    return shutil.which(name) or program


def redirect(cmd: list[str]) -> list[str]:
    """`cmd`, or the same command through the launcher's python when cmd[0] is a launcher."""
    if os.name != "nt" or not cmd:
        return cmd
    found = _launcher(_find(os.fspath(cmd[0])))
    if not found or not found[1]:
        return cmd
    launcher, python = found
    return [python, "-c", _RUN_LAUNCHER, launcher, *cmd[1:]]


def refusal(program: str) -> str:
    """Why `program` must not be started, or "" when it may be."""
    found = _launcher(_find(program)) if os.name == "nt" else None
    return (f"skillcheck refused to start {found[0]}: antivirus can freeze the machine while scanning a launcher "
            "like this, and its python could not be used instead") if found else ""


def _shell_refusal(line: str) -> str:
    """The same for a cmd.exe command line. cmd.exe does find .cmd files, so skillcheck's shims win its lookup."""
    at_command = True
    for token in _SHELL_TOKEN.findall(line):
        if token[0] in "&|()":
            at_command = True
        elif at_command:
            at_command = False
            program = token.strip('"')
            why = refusal(shutil.which(program) or program)
            if why:
                return why
    return ""


def _command_line_refusal(line: str) -> str:
    match = re.match(r'\s*(?:"([^"]*)"|(\S+))\s*(.*)', line, re.S)
    if not match:
        return ""
    program = match.group(1) or match.group(2) or ""
    why = refusal(program)
    if why or ntpath.basename(program).lower() not in ("cmd", "cmd.exe"):
        return why
    inner = re.sub(r"^.*?/[ck]\s*", "", match.group(3), count=1, flags=re.S | re.I)
    return _shell_refusal(inner[1:-1] if inner[:1] == inner[-1:] == '"' else inner)


def _audit(event: str, args: tuple) -> None:
    if event == "subprocess.Popen":                    # args: program or None, the whole command line, cwd, env
        why = (refusal(os.fsdecode(args[0])) if args[0] else "") or _command_line_refusal(args[1])
    elif event == "_winapi.CreateProcess":             # only the program: python reports the command line garbled here
        why = refusal(args[0]) if args[0] else ""
    elif event == "os.system":
        why = _shell_refusal(os.fsdecode(args[0]))
    elif event in ("os.startfile", "os.startfile/2", "os.exec"):
        why = refusal(os.fsdecode(args[0]))
    elif event == "os.spawn":
        why = refusal(os.fsdecode(args[1]))
    else:
        return
    if why:
        raise PermissionError(why)


def install() -> None:
    """Guard this process: launchers it starts run through their python, and any other way to start one is refused."""
    if os.name != "nt" or getattr(sys, "_skillcheck_launch_guard", False):
        return
    sys._skillcheck_launch_guard = True  # type: ignore[attr-defined]
    start = subprocess.Popen.__init__

    def guarded(self, args, *rest, **kwargs):
        if isinstance(args, os.PathLike):
            args = [os.fspath(args)]
        if isinstance(args, (list, tuple)) and not kwargs.get("shell"):
            args = redirect(list(args))
        start(self, args, *rest, **kwargs)

    subprocess.Popen.__init__ = guarded  # type: ignore[method-assign]
    sys.addaudithook(_audit)
