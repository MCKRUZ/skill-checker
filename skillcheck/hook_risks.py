"""Notes about one hook's command, in the same two levels as the MCP server notes (mcp_risks):

  * problem: needs attention now. A key or password written in the command (anyone who reads the settings file has
    it), or a script the command runs that isn't there (the hook fails every time it fires, often silently).
  * review: worth knowing. It downloads code and runs it straight away; it deletes files recursively; it runs before
    or after every tool Claude uses, so it adds to every step.

Secrets spotted here are masked wherever the app shows the command, and such a hook isn't editable in the app (an
edit of the masked text would destroy the secret).
"""
from __future__ import annotations

import os
import re
import shlex
from pathlib import Path

from .mcp_risks import _KNOWN, _OPTION, MASK, PROBLEM, REVIEW, _secret_args

_SCRIPT = re.compile(r"\.(?:py|ps1|psm1|js|mjs|cjs|ts|sh|bash|cmd|bat|rb)$", re.I)
_FETCH_RUN = re.compile(r"(?:curl|wget)\b[^|]*\|\s*(?:ba|z)?sh\b|(?:iwr|irm|invoke-webrequest|invoke-restmethod)\b[^|]*"
                        r"\|\s*iex\b|\biex\s*\(\s*(?:iwr|irm|new-object)", re.I)
_DELETE = re.compile(r"\brm\s+-[a-z]*r[a-z]*f?\b|\brm\s+-[a-z]*f[a-z]*r\b|remove-item\b[^;|&]*-recurse|\brmdir\s+/s\b|"
                     r"\brd\s+/s\b|shutil\.rmtree", re.I)
EVERY_TOOL = ("PreToolUse", "PostToolUse")
_BASH_DRIVE = re.compile(r"^/([A-Za-z])/")      # Git Bash's /c/Users/... for C:/Users/...
# Values given to a name that says it holds a key (API_KEY=..., "client_secret": "...", password = '...'). A value that
# only names where a key is kept ($TOKEN, os.environ[...], process.env.X, get_token(...)) is code, not a key.
_SECRET_NAME = r"\w*(?:api[_-]?key|access[_-]?key|auth[_-]?key|token|secret|password|passwd|pwd|credential)[\w-]*"
# Each quote style is matched by its own closing quote, so a value holding the other quote is still masked whole.
_QUOTED = re.compile(rf"""(\b{_SECRET_NAME}["']?\s*[:=]\s*)(?:"((?:\\.|[^"\\\n])*)"|'([^'\n]*)')""", re.I)
_BARE = re.compile(rf"""(\b{_SECRET_NAME}\s*[:=]\s*)([^\s"'`,;)\]}}]{{8,}})""", re.I)
# A bare value that is code: a variable, an environment lookup or a call.
_CODE = re.compile(r"(?:\$|%|(?:os|process|sys|args?|self|this|options?|config)\.|env\b|getenv\b|[A-Za-z_][\w.]*\()",
                   re.I)
_DOUBLE_QUOTED_VARIABLE = re.compile(r"\$\{?\w+\}?|%\w+%")     # in single quotes, $X is literal text
_BEARER = re.compile(r"\b((?:Bearer|Basic|Token)\s+)([A-Za-z0-9._~+/=-]{8,})", re.I)
_USERINFO = re.compile(r"(\b[a-z][\w+.-]*://)[^/\s'\"]+@", re.I)   # up to the last @ before the host
PEM = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)", re.S)
_QUERY = re.compile(r"([?&][\w-]*(?:key|token|secret|password|sig|signature|auth)[\w-]*=)[^&\s#'\"]+", re.I)


def _words(command: str) -> list[str]:
    try:
        return shlex.split(command, posix=False)
    except ValueError:
        return command.split()


def exec_form(hook: dict) -> bool:
    """Claude Code's exec form: with `args`, `command` is only the program, run with `args` and no shell."""
    return isinstance(hook.get("args"), list)


def command_line(hook: dict) -> str:
    """A command hook's whole command as one line: in exec form the program and each argument, any holding a space
    quoted, so every check (scripts, keys, notes) reads what Claude Code runs, never the program name alone."""
    command = str(hook.get("command", "") or "")
    if not exec_form(hook):
        return command
    words = [command, *(str(a) for a in hook["args"])]
    return " ".join(f'"{w}"' if not w or any(c.isspace() for c in w) else w for w in words)


def has_secret(command: str) -> bool:
    """Whether masking would change it. The two must agree: a command shown masked is never offered for editing,
    or saving it would write the mask over the key."""
    return masked(command) != command


def masked(command: str) -> str:
    """The command with every key or password spotted in it masked."""
    command = PEM.sub(MASK, command)
    words = _words(command)
    for i in _secret_args(words):
        option = _OPTION.match(words[i])
        if not option and _KNOWN.search(words[i]):
            continue                    # a key shaped like a known one: only the key is masked, below
        value = option.group(3) if option else words[i]
        if len(value) >= 4:
            command = command.replace(value, MASK)
    command = _KNOWN.sub(MASK, command)
    command = _QUOTED.sub(_quoted, command)
    command = _BARE.sub(lambda m: m.group(0) if _CODE.match(m.group(2)) or m.group(2).isdigit()
                        or m.group(2) == MASK else m.group(1) + MASK, command)
    command = _BEARER.sub(lambda m: m.group(1) + MASK, command)    # even a plain word: it may be a password
    command = _USERINFO.sub(lambda m: m.group(1) + MASK + "@", command)
    return _QUERY.sub(lambda m: m.group(1) + MASK, command)


def _quoted(m: re.Match) -> str:
    double, single = m.group(2), m.group(3)
    value = double if double is not None else single
    if len(value) < 4 or (double is not None and _DOUBLE_QUOTED_VARIABLE.fullmatch(double)):
        return m.group(0)
    quote = '"' if double is not None else "'"
    return f"{m.group(1)}{quote}{MASK}{quote}"


def _expand(word: str, home: Path, project: Path | None, plugin_root: Path | None) -> str:
    word = word.strip("\"'")
    for name, value in (("CLAUDE_PROJECT_DIR", project), ("CLAUDE_PLUGIN_ROOT", plugin_root)):
        if value is not None:
            word = word.replace(f"${{{name}}}", str(value)).replace(f"${name}", str(value)) \
                       .replace(f"%{name}%", str(value))
    word = word.replace("$HOME", str(home)).replace("${HOME}", str(home)).replace("%USERPROFILE%", str(home))
    return str(home) + word[1:] if word.startswith("~") else word


def script_paths(command: str, home: Path, project: Path | None = None,
                 plugin_root: Path | None = None) -> list[tuple[str, Path]]:
    """Each script file the command names by path: the path as written (variables filled in) and where it points,
    whether or not it is there. A name with a variable left in it, or a bare file name (found through the PATH or
    the working folder), can't be placed and isn't listed."""
    out = []
    for word in _words(command):
        path = _expand(word, home, project, plugin_root)
        if not _SCRIPT.search(path) or "$" in path or "%" in path:
            continue
        real = _BASH_DRIVE.sub(lambda m: f"{m.group(1).upper()}:/", path) if os.name == "nt" else path
        p = Path(os.path.expandvars(real))
        if path.startswith(".") and not p.is_absolute():
            if project is None:     # outside a project the folder a hook runs in varies
                continue
            p = project / p         # Claude Code runs a project's hooks in the project folder
        if p.is_absolute() or path.startswith((".", "/")):
            out.append((path, p))
    return out


def missing_scripts(command: str, home: Path, project: Path | None = None,
                    plugin_root: Path | None = None) -> list[str]:
    """Script files the command names by path that aren't there."""
    return [path for path, p in script_paths(command, home, project, plugin_root) if not p.exists()]


def notes(event: str, matcher: str, command: str, home: Path, project: Path | None = None,
          plugin_root: Path | None = None) -> list[dict]:
    out = []
    if has_secret(command):
        out.append({"level": PROBLEM, "code": "secret_in_command",
                    "text": "A key or password is written in its command, where anyone who reads the settings file "
                            "sees it. Move it into an environment variable."})
    for path in missing_scripts(command, home, project, plugin_root):
        out.append({"level": PROBLEM, "code": "missing_script",
                    "text": f"It runs {path}, which isn't there, so the hook fails every time it fires."})
    if _FETCH_RUN.search(command):
        out.append({"level": REVIEW, "code": "runs_downloaded_code",
                    "text": "It downloads code and runs it straight away, so what runs can change without anyone "
                            "looking."})
    if _DELETE.search(command):
        out.append({"level": REVIEW, "code": "deletes_files",
                    "text": "It deletes folders with everything in them."})
    if event in EVERY_TOOL and matcher in ("", "*", ".*"):
        out.append({"level": REVIEW, "code": "every_tool",
                    "text": "It runs at every tool Claude uses, so it adds its time to every step."})
    return out
