"""What skillcheck finds about one hook by looking around this PC, for free, so neither the owner nor Claude has to:
  * a folder its script names that isn't here, or is empty (a lessons folder it loads that holds nothing);
  * a tool server tool it names that no Claude session has had lately (one removed months ago);
  * a script it hands work to, next to its own, that isn't there.

Only whether a path exists, and whether a folder holds anything, is read: never what a file says. Only paths written
out whole are judged. A path built while the hook runs (a variable or a wildcard in it) is skipped, never guessed.
These findings are stable, so they are also what Claude is told when it explains the hook: an answer is asked again
only when one of them changes.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import hook_traits, tool_names

MAX_PATHS = 8
_HOME = r"\$env:(?:USERPROFILE|HOME)|\$\{HOME\}|\$HOME\b|%USERPROFILE%|~"
_ROOTS = {"CLAUDE_PLUGIN_ROOT": "plugin", "CLAUDE_PROJECT_DIR": "project"}
_ROOT = "|".join(rf"\$\{{{n}\}}|\${n}\b|\$env:{n}|%{n}%" for n in _ROOTS)
_PIECE = r"[\w.@+-]+"
# A start, then separator-led pieces. What follows decides: a variable, wildcard or brace means it is built at run time.
_WRITTEN = re.compile(rf"(?<![\w$%~])({_HOME}|{_ROOT})((?:[/\\]{_PIECE})+)[/\\]?(?![\w$%*{{(/\\])", re.I)
_PATH_HOME = re.compile(r"""Path\.home\(\)((?:\s*/\s*(["'])[^"'\n]+\2)+)(?!\s*/)""")
_HOMEDIR = re.compile(r"""homedir\(\)\s*,((?:\s*(["'])[^"'\n]+\2\s*,?)+)\s*\)""")
_QUOTED = re.compile(r"""(["'])([^"'\n]+)\1""")
_ANCHORED = re.compile(r"^(?:PSScriptRoot|SCRIPT_DIR)[/\\](.+)$", re.I)


def findings(text: str, script: Path | None, home: Path, project: Path | None, plugin_root: Path | None,
             known: tool_names.KnownTools | None, everywhere: bool) -> list[dict]:
    """[{code, text}] in the order they were found. `known` is None until the session logs have been read whole:
    from part of them a tool used this week can look gone, so tools aren't judged until then."""
    lines = "\n".join(line for line in _code_lines(text))
    out = _paths(lines, home, project, plugin_root)
    if known is not None:
        out += _tools(lines, known, everywhere)
    if script is not None:
        out += _hand_offs(lines, script)
    return out


def _code_lines(text: str):
    for raw in text.splitlines():
        line = raw.strip()
        if line and not hook_traits._COMMENT.match(line):
            yield line


def _written(lines: str, home: Path, project: Path | None, plugin_root: Path | None):
    for m in _WRITTEN.finditer(lines):
        start = m.group(1)
        name = start.strip("${}%").removeprefix("env:").upper()
        base = {"plugin": plugin_root, "project": project}.get(_ROOTS.get(name, ""), home)
        if base is not None:
            yield base, [p for p in re.split(r"[/\\]", m.group(2)) if p]
    for m in _PATH_HOME.finditer(lines):
        yield home, [q[1] for q in _QUOTED.findall(m.group(1))]
    for m in _HOMEDIR.finditer(lines):
        yield home, [q[1] for q in _QUOTED.findall(m.group(1))]


def _paths(lines: str, home: Path, project: Path | None, plugin_root: Path | None) -> list[dict]:
    out, seen = [], set()
    for base, parts in _written(lines, home, project, plugin_root):
        if not parts:
            continue
        path = base.joinpath(*parts)
        folder = path.parent if Path(parts[-1]).suffix else path      # a file may be made later: judge its folder
        if folder in seen or folder == home or len(out) == MAX_PATHS:
            continue
        seen.add(folder)
        shown = _shown(folder, home)
        if not folder.exists():
            out.append({"code": "missing_path", "text": f"It names the folder {shown}, which isn't on this PC."})
        elif folder.is_dir() and not any(folder.iterdir()):
            out.append({"code": "empty_folder", "text": f"It names the folder {shown}, which is empty."})
    return out


def _shown(path: Path, home: Path) -> str:
    try:
        return "~/" + path.relative_to(home).as_posix()
    except ValueError:
        return path.as_posix()


def _tools(lines: str, known: tool_names.KnownTools, everywhere: bool) -> list[dict]:
    full = "\n".join(m[0] for m in tool_names.FULL_RE.finditer(lines))       # only full tool names are judged
    return [{"code": "gone_tool",
             "text": f"It names the tool {p.name}, which no Claude session has had in the last "
                     f"{tool_names.RECENT_DAYS} days."}
            for p in tool_names.problems({"script": full}, known, everywhere)]


def _hand_offs(lines: str, script: Path) -> list[dict]:
    """Only a script placed next to this one ($PSScriptRoot, SCRIPT_DIR) can be found: a bare name may be on the PATH,
    and a relative one depends on the folder the hook runs in."""
    out = []
    for name in hook_traits.hand_offs(lines, script.name):
        m = _ANCHORED.match(name)
        if m and not (script.parent / m.group(1).replace("\\", "/")).resolve().exists():
            shown = re.split(r"[/\\]", m.group(1))[-1]
            out.append({"code": "missing_hand_off", "text": f"It hands work to {shown}, which isn't there."})
    return out
