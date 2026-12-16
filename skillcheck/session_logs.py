"""Skill runs recorded in Claude Code's session logs (~/.claude/projects), and which imported skill each run belongs
to. A run is either Claude calling its Skill tool or the user typing a slash command; both name the skill the way
Claude Code addresses it, so the same text can mean different skills depending on where it ran."""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

TOOL_MARK = b'"Skill"'
COMMAND_MARK = b"<command-name>"
COMMAND = re.compile(r"<command-name>\s*/?([^<\s]+)\s*</command-name>")
WORKTREE = re.compile(r"[\\/]\.claude[\\/]worktrees[\\/]", re.IGNORECASE)
CLAUDE_AI_PREFIX = "anthropic-skills"
CHUNK = 8 << 20


@dataclass(frozen=True)
class Event:
    id: str        # the tool call's id, or the logged line's id for a slash command: copies of a line share it
    name: str      # as Claude Code addressed the skill, without a leading slash
    kind: str      # claude (it chose the skill) | command (someone typed /name)
    at: str        # when, as logged (UTC)
    cwd: str       # the folder the session ran in
    session: str


def log_files(root: Path) -> list[Path]:
    """Every session log, helper-agent logs included."""
    if not root.is_dir():
        return []
    found: list[Path] = []
    for project in sorted(p for p in root.iterdir() if p.is_dir()):
        found += sorted(project.glob("*.jsonl"))
        found += sorted(project.glob("*/subagents/**/*.jsonl"))
    return found


def project_of(cwd: str) -> str:
    """The project a folder belongs to: a session in one of a project's worktrees counts for the project."""
    return WORKTREE.split(cwd, maxsplit=1)[0]


def _text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text")
    return ""


def events_in_line(line: bytes) -> list[Event]:
    """The runs one log line records. Only the assistant's own turns and the user's turns count: the log also
    repeats both inside request copies and attachments, which would count each run several times."""
    if TOOL_MARK not in line and COMMAND_MARK not in line:
        return []
    try:
        entry = json.loads(line)
    except ValueError:
        return []
    if not isinstance(entry, dict) or not entry.get("timestamp") or entry.get("isMeta") or entry.get("isCompactSummary"):
        return []
    message = entry.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    where = dict(at=str(entry["timestamp"]), cwd=str(entry.get("cwd") or ""), session=str(entry.get("sessionId") or ""))
    if entry.get("type") == "assistant" and isinstance(content, list):
        return [Event(id=str(c["id"]), name=c["input"]["skill"], kind="claude", **where)
                for c in content
                if isinstance(c, dict) and c.get("type") == "tool_use" and c.get("name") == "Skill" and c.get("id")
                and isinstance(c.get("input"), dict) and isinstance(c["input"].get("skill"), str)]
    if entry.get("type") == "user":
        key = str(entry.get("uuid") or hashlib.sha1(line).hexdigest())
        return [Event(id=f"{key}#{i}", name=name, kind="command", **where)
                for i, name in enumerate(COMMAND.findall(_text(content)))]
    return []


def read_new(path: Path, offset: int, chunk: int = CHUNK,
             parse: Callable[[bytes], list] = events_in_line) -> tuple[list, int]:
    """What `parse` finds in the lines logged after `offset` (skill runs, by default), and the offset to read from next
    time. A session still running may have half written its last line, so reading stops at the last complete line."""
    events: list = []
    start = offset
    carry = b""
    with path.open("rb") as f:
        f.seek(offset)
        while block := f.read(chunk):
            data = carry + block
            cut = data.rfind(b"\n")
            if cut < 0:
                carry = data
                continue
            for line in data[:cut].split(b"\n"):
                events += parse(line)
            start += cut + 1
            carry = data[cut + 1:]
    return events, start


# ---------------------------------------------------------------------------------------------- attribution
def _origin(skill: dict) -> dict:
    return skill.get("origin") or {}


def _folder(skill: dict) -> str:
    rel = str(_origin(skill).get("rel") or "").replace("\\", "/").rstrip("/")
    return rel.rsplit("/", 1)[-1] or skill["name"]


def _named(skill: dict, name: str) -> bool:
    return skill["name"] == name or _folder(skill) == name


def _personal(skill: dict) -> bool:
    o = _origin(skill)
    return o.get("applies") == "global" and o.get("via") not in ("plugin", "claude_ai")


def _in_project(skill: dict, place: str) -> bool:
    project = _origin(skill).get("project")
    if _origin(skill).get("applies") != "project" or not project or not place:
        return False
    folder, here = os.path.normcase(project).rstrip("\\/"), os.path.normcase(place)
    return here == folder or here.startswith(folder + os.sep)


def _plugin_name(skill: dict) -> str:
    return str(_origin(skill).get("plugin") or "").split("@", 1)[0]


def _one(group: list[dict]) -> tuple[str, str | None]:
    return ("matched", group[0]["id"]) if len(group) == 1 else ("ambiguous", None)


def _namespaced(name: str, place: str, skills: list[dict]) -> list[dict]:
    prefix, short = name.split(":", 1)
    if prefix == CLAUDE_AI_PREFIX:
        return [s for s in skills if _origin(s).get("via") == "claude_ai" and _named(s, short)]
    hits = [s for s in skills if _origin(s).get("via") == "plugin" and _plugin_name(s) == prefix and _named(s, short)]
    if len(hits) > 1:      # the same plugin enabled here and globally: the copy for this project answers
        hits = [s for s in hits if _in_project(s, place)] or [s for s in hits if _origin(s).get("applies") == "global"]
    return hits


def resolve(raw: str, cwd: str, skills: list[dict]) -> tuple[str, str | None]:
    """Which skill a logged name meant: ("matched", id), ("ambiguous", None) when several fit, or
    ("unmatched", None) for built-in commands and skills that are not imported. Never a guess."""
    name = raw.strip().lstrip("/")
    place = project_of(cwd)
    loose = [s for s in skills if _origin(s).get("via") != "plugin"]      # plugin skills are always namespaced
    exact = [s for s in loose if s["name"] == name]
    # Claude Code runs a personal skill over a project skill of the same name.
    for group in ([s for s in exact if _personal(s)], [s for s in exact if _in_project(s, place)]):
        if group:
            return _one(group)
    if ":" in name:
        hits = _namespaced(name, place, skills)
        if hits:
            return _one(hits)
    nearby = [s for s in loose if _named(s, name) and _in_project(s, place)]
    if nearby:
        return _one(nearby)
    anywhere = [s for s in loose if _named(s, name)]
    return _one(anywhere) if anywhere else ("unmatched", None)
