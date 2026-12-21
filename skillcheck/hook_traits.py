"""What a hook's script suggests it does, from its text alone: nothing is run. Each trait is a pattern seen on a line
that isn't a comment, so a scan says "its code suggests this", never that a script doesn't do something: a pattern
can miss, and code can be built at run time. Also the other scripts it hands off to, which aren't read, and the
script's text with its keys masked, for showing it or sending it to Claude.
"""
from __future__ import annotations

import re
from pathlib import Path

from .hook_risks import masked
from .mcp_risks import MASK

SCAN_BYTES = 256 * 1024
SHELL = frozenset({"", ".sh", ".bash", ".cmd", ".bat", ".ps1", ".psm1"})     # "" is a command with no script
ADDS_PLAIN_TEXT = frozenset({"SessionStart", "UserPromptSubmit"})
MAX_HAND_OFFS = 10

_COMMENT = re.compile(r"^(?:#(?!!)|//|::|rem\s|\*|<#|/\*)", re.I)
_URL = re.compile(r"\bhttps?://\S+")
_PATTERNS = {
    "blocks": re.compile(r"""\bexit\s*\(?\s*2\b|\.exit\(\s*2\s*\)|\bdecision["']?\s*[:=]\s*["']block\b|"""
                         r"""permissionDecision["']?\s*[:=]\s*["'](?:deny|ask)\b|\bcontinue["']?\s*[:=]\s*false\b""",
                         re.I),
    "adds_context": re.compile(r"\badditionalContext\b|\bhookSpecificOutput\b"),
    "network": re.compile(r"\bhttps?://[\w.-]+|\brequests\.(?:get|post|put|patch|delete|request|Session)\b|"
                          r"\burllib\b|\bhttp\.client\b|\bhttpx\b|\baiohttp\b|\bfetch\(|\baxios\b|"
                          r"\bInvoke-(?:WebRequest|RestMethod)\b|\bcurl\b|\bwget\b|\bhttps?\.(?:get|request)\(",
                          re.I),
    "writes_files": re.compile(r"""\b(?:writeFile|appendFile|createWriteStream)(?:Sync)?\b|"""
                               r"""\bopen\([^)\n]*["'][wax]b?\+?["']|\.write_(?:text|bytes)\(|"""
                               r"""\b(?:Out-File|Set-Content|Add-Content|New-Item|Remove-Item)\b|\btee\b|"""
                               r"""\bshutil\.(?:copy|move|rmtree)|\bos\.(?:replace|rename|remove|makedirs)\(|"""
                               r"""\.mkdir\(|\bmkdir\b|\brm\s+-""", re.I),
    "runs_programs": re.compile(r"\bsubprocess\b|\bchild_process\b|\bspawn(?:Sync)?\(|\bexec(?:Sync|File|FileSync)?\(|"
                                r"\bos\.(?:system|popen|exec\w*)\(|\bStart-Process\b|\bPopen\b"),
    "reads_transcript": re.compile(r"\btranscript_?path\b", re.I),
}
_PRINTS = re.compile(r"\b(?:print|echo|console\.log|Write-Output|sys\.stdout\.write|process\.stdout\.write)\b")
_REDIRECT = re.compile(r"""(?<![<>=!-])>>?\s*(?!&|/dev/null|\$null|nul\b)["']?[\w$~./\\{}%-]""", re.I)
_SCRIPT_NAME = re.compile(r"(?<![\w/\\.-])((?:\.{1,2}[/\\])?[\w./\\-]*\w\.(?:py|js|mjs|cjs|ts|sh|bash|ps1|psm1|cmd|"
                          r"bat|rb))\b", re.I)
_ASSIGNED = re.compile(r"""((?:api[_-]?key|token|secret|password|passwd|pwd)[\w-]*["']?\s*[:=]\s*["']?)"""
                       r"""([A-Za-z0-9_\-+/=]{8,})(?![\w(.\-])""", re.I)


def read(script: Path) -> tuple[str, bool]:
    """The script's text up to SCAN_BYTES, and whether there was more. A binary file gives ''."""
    try:
        with open(script, "rb") as f:
            data = f.read(SCAN_BYTES + 1)
    except OSError:
        return "", False
    if b"\x00" in data[:SCAN_BYTES]:
        return "", False
    return data[:SCAN_BYTES].decode("utf-8", "ignore"), len(data) > SCAN_BYTES


def _code_lines(text: str):
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if line and not _COMMENT.match(line):
            yield number, line


def traits(text: str, event: str, suffix: str) -> list[dict]:
    """[{"code", "line"}] in a fixed order, each with the first line it was seen on."""
    shell = suffix.lower() in SHELL
    first: dict[str, int] = {}
    for number, line in _code_lines(text):
        for code, pattern in _PATTERNS.items():
            if code not in first and not (code == "runs_programs" and shell) and pattern.search(line):
                first[code] = number
        if "adds_context" not in first and event in ADDS_PLAIN_TEXT and _PRINTS.search(line):
            first["adds_context"] = number
        if "writes_files" not in first and shell and _REDIRECT.search(_URL.sub("", line)):
            first["writes_files"] = number
    return [{"code": code, "line": first[code]} for code in _PATTERNS if code in first]


def hand_offs(text: str, own_name: str) -> list[str]:
    """Other script files the text names, as written: the work they do isn't read here."""
    found: list[str] = []
    for line in text.splitlines():
        for m in _SCRIPT_NAME.finditer(_URL.sub("", line)):
            name = re.sub(r"^\.[/\\]", "", m.group(1))
            if Path(name).name.lower() != own_name.lower() and name not in found:
                found.append(name)
    return found[:MAX_HAND_OFFS]


def masked_text(text: str) -> str:
    """The text with every key spotted in it masked, line by line, including values given to a name like API_KEY."""
    return "\n".join(_ASSIGNED.sub(lambda m: m.group(1) + MASK, masked(line)) for line in text.split("\n"))
