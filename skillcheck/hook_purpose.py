"""Why a hook is there, in the words of whoever set it up: the opening note of the script it runs, the prompt of a
prompt hook, its plugin's hook file or description, or the text it shows while it runs. And the family a script
belongs to, from the folder it sits in, so related hooks can be grouped.

These words come from files on this computer that others may have written. The page shows them as plain text, with
any key masked by the caller, and nothing here acts on them.
"""
from __future__ import annotations

import re
from pathlib import Path

READ_BYTES = 8192           # an opening note sits at the top; a script is never read past this
MAX_CHARS = 300
FULL_CHARS = 1500           # the whole opening note, shown in a hook's side panel
LOOSE = "Your hooks folder"
PROMPT_KINDS = ("prompt", "agent")
GENERIC = frozenset({"hooks", "hook", "scripts", "script", "bin", "dist", "build", "out", "src", "lib", "packages",
                     "cli", ".claude"})

_NOT_A_NOTE = re.compile(r"^(?:#!|['\"]use strict['\"];?$|//\s*@ts-|#\s*-\*-|#requires\b|set-strictmode\b|"
                         r"@echo\s+off\b)", re.I)
_LEGAL = re.compile(r"\b(?:copyright|spdx-license-identifier|all rights reserved)\b|@license\b|©", re.I)
_RULE = re.compile(r"^[\s=\-*#_~/+.]{3,}$")             # a banner line
_KEYWORD = re.compile(r"^\.[A-Z]+(?:\s+\S+)?$")         # PowerShell help: .SYNOPSIS, .PARAMETER Name
_TAG = re.compile(r"^@\w+")                             # a docblock tag ends the prose
_HISTORY = re.compile(r"^(?:updated|rewrote|rewritten|changed|fixed|added|modified|created)\b.*\d{4}-\d{2}", re.I)
_LINE = re.compile(r"^(#|//|::|rem\s)", re.I)
_DOC = re.compile(r'^[rRuU]?("""|\'\'\')')
_SENTENCE = re.compile(r"[.!?](?=\s|$)")


def short(text: str) -> str:
    """At most MAX_CHARS: cut after the last whole sentence that fits, or else at a word."""
    if len(text) <= MAX_CHARS:
        return text
    cut = text[:MAX_CHARS]
    ends = [m.end() for m in _SENTENCE.finditer(cut)]
    if ends and ends[-1] >= 60:
        return cut[:ends[-1]]
    return cut.rsplit(" ", 1)[0].rstrip(",;:") + "…"


def note_in(text: str, name: str = "") -> str:
    """The first paragraph of the comment or docstring a script opens with, without the script's own file name in
    front; '' when code comes first."""
    paras = _paragraphs(_opening(text), name)
    if not paras:
        return ""
    first = paras[0]
    if len(paras) > 1 and (len(first.split()) < 4 or first[-1] not in ".!?"):   # a heading: add what it does
        first += (" " if first[-1] in ".!?:" else ": ") + paras[1]
    return short(" ".join(first.split()))


def full_note(text: str, name: str = "") -> str:
    """Every paragraph of the note a script opens with, a blank line between them, up to FULL_CHARS; '' when code
    comes first. Like note_in, it stops at a docblock tag or a dated history line."""
    out = ""
    for para in _paragraphs(_opening(text), name):
        para = " ".join(para.split())
        if len(out) + len(para) + 2 > FULL_CHARS:
            return f"{out}\n\n…" if out else para[:FULL_CHARS].rsplit(" ", 1)[0] + "…"
        out = f"{out}\n\n{para}" if out else para
    return out


def _opening(text: str) -> list[str]:
    """The lines of the comment or docstring a script opens with; [] when code comes first."""
    lines = text.lstrip("\ufeff").splitlines()
    i = 0
    while i < len(lines) and (not lines[i].strip() or _NOT_A_NOTE.match(lines[i].strip())):
        i += 1
    if i == len(lines):
        return []
    first = lines[i].strip()
    if doc := _DOC.match(first):
        return _block(lines, i, doc.end(), doc.group(1))
    if first.startswith("/*"):
        return _block(lines, i, 2, "*/")
    if first.startswith("<#"):
        return _block(lines, i, 2, "#>")
    if line := _LINE.match(first):
        return _line_comments(lines, i, line.group(1).lower())
    return []


def _block(lines: list[str], i: int, skip: int, close: str) -> list[str]:
    out, rest = [], lines[i].strip()[skip:]
    while True:
        if close in rest:
            out.append(rest.split(close, 1)[0])
            return out
        out.append(rest)
        i += 1
        if i >= len(lines):
            return out
        rest = lines[i]


def _line_comments(lines: list[str], i: int, prefix: str) -> list[str]:
    out = []
    for line in lines[i:]:
        m = _LINE.match(line.strip())
        if not m or m.group(1).lower() != prefix:
            break
        out.append(line.strip()[len(m.group(1)):])
    return out


def _paragraphs(body: list[str], name: str) -> list[str]:
    paras, cur = [], []
    for raw in body:
        s = raw.strip().lstrip("*").strip()
        if _NOT_A_NOTE.match(s) or _LEGAL.search(s) or (s and _RULE.match(s)):
            continue
        if not s or _KEYWORD.match(s) or _TAG.match(s) or _HISTORY.match(s):
            if cur:
                paras.append(" ".join(cur))
                cur = []
            if _TAG.match(s) or _HISTORY.match(s):
                break
            continue
        cur.append(s)
    if cur:
        paras.append(" ".join(cur))
    return [_without_name(paras[0], name), *paras[1:]] if paras else []


def _without_name(text: str, name: str) -> str:
    if name and text.lower().startswith(name.lower()):
        rest = text[len(name):].lstrip(" \t—–-:")
        return rest or text
    return text


def paragraph(text: str) -> str:
    """The first paragraph of a prompt or description, on one line and cut short."""
    return short(" ".join(re.split(r"\n\s*\n", text.strip(), maxsplit=1)[0].split()))


def family(script: Path, home: Path) -> str:
    """The folder family a script belongs to: its subfolder of ~/.claude/hooks, LOOSE when it sits there directly,
    otherwise the nearest folder above it whose name says more than 'hooks', 'dist' or 'src'."""
    try:
        under = script.relative_to(home / ".claude" / "hooks").parts
    except ValueError:
        under = None
    if under is not None:
        return under[0] if len(under) > 1 else LOOSE
    for folder in script.parents:
        if folder == home or folder.parent == folder:
            break
        if folder.name.lower() not in GENERIC:
            return folder.name
    return script.parent.name


class Reader:
    """Scripts' opening notes, each script read once per listing and only its first READ_BYTES."""

    def __init__(self) -> None:
        self._notes: dict[str, str] = {}

    def note(self, script: Path) -> str:
        key = str(script)
        if key not in self._notes:
            self._notes[key] = note_in(_head(script), script.name)
        return self._notes[key]


def _head(script: Path) -> str:
    try:
        with open(script, "rb") as f:
            return f.read(READ_BYTES).decode("utf-8", "replace")
    except OSError:
        return ""


def purpose(kind: str, prompt: str, scripts: list[Path], reader: Reader, hooks_about: str, plugin_about: str,
            status: str) -> tuple[str, str]:
    """Why the hook is there and where those words come from: 'script', 'prompt', 'hooks_file', 'plugin', 'status',
    or ('', '') when nothing says."""
    for script in scripts:
        if note := reader.note(script):
            return note, "script"
    candidates = ((prompt if kind in PROMPT_KINDS else "", "prompt"), (hooks_about, "hooks_file"),
                  (plugin_about, "plugin"), (status, "status"))
    for text, source in candidates:
        if words := paragraph(text):
            return words, source
    return "", ""
