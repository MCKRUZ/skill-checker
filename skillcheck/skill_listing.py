"""The list of skills Claude sees at the start of a chat.

Claude picks skills from this list, and it has a fixed size. When it is full, Claude Code shortens some descriptions or
leaves them out, and a skill listed by name alone is rarely picked. Claude Code writes the list into each chat's log, so
this reads what Claude was really shown. Only names and how much of each description survived are kept. The log format
is undocumented: anything unexpected in it is skipped."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

LISTING_LIMIT = 1536            # characters of description + when_to_use that Claude Code keeps for one skill
NEWEST_LOGS = 40                # the newest chat is among these, whichever one was written to last
SEARCH_BYTES = 4_000_000        # the first list is near the start of a log
LINE_BYTES = 1_000_000
MARK = b'"skill_listing"'

FULL, CUT, NAME_ONLY = "full", "cut", "name"


@dataclass(frozen=True)
class Listing:
    seen_at: str                # when the chat was shown the list
    cwd: str                    # the folder the chat ran in
    size: int                   # characters in the list
    skills: dict[str, str]      # each skill, as Claude Code calls it -> FULL, CUT or NAME_ONLY


def hidden(frontmatter: dict) -> bool:
    """Whether only the user can start the skill, which also keeps it off the list."""
    return str(frontmatter.get("disable-model-invocation")).lower() in ("true", "yes", "on", "1")


def listed_text(frontmatter: dict) -> str:
    """What Claude Code puts in the list for a skill, before any cut."""
    return " ".join(" ".join(str(frontmatter.get(k) or "").split()) for k in ("description", "when_to_use")).strip()


def tokens(name: str, frontmatter: dict) -> int:
    """About what a skill's line in the list costs in every chat."""
    return 0 if hidden(frontmatter) else round(len(name + listed_text(frontmatter)[:LISTING_LIMIT]) / 4)


def _states(content: str, names: set[str]) -> dict[str, str]:
    found: dict[str, str] = {}
    last = ""
    for line in content.splitlines():
        entry = line[2:] if line.startswith("- ") else ""
        name = entry if entry in names else next(
            (entry[:i] for i in range(len(entry)) if entry.startswith(": ", i) and entry[:i] in names), "")
        if name and name not in found:
            last = name
            found[name] = NAME_ONLY if entry == name else FULL
        if last and found[last] != NAME_ONLY:           # a description can run over several lines
            found[last] = CUT if line.rstrip().endswith("…") else FULL
    return found


def parse(line: bytes) -> Listing | None:
    """The full list in one log line; None for any other line, and for lists sent to scripts rather than chats."""
    if MARK not in line:
        return None
    try:
        entry = json.loads(line)
    except ValueError:
        return None
    sent = entry.get("attachment") if isinstance(entry, dict) else None
    if not isinstance(sent, dict) or sent.get("type") != "skill_listing" or not sent.get("isInitial"):
        return None
    names, content, when = sent.get("names"), sent.get("content"), entry.get("timestamp")
    if not isinstance(names, list) or not isinstance(content, str) or not isinstance(when, str):
        return None
    if str(entry.get("entrypoint") or "").startswith("sdk") or entry.get("isSidechain"):
        return None
    skills = _states(content, {n for n in names if isinstance(n, str)})
    return Listing(when, str(entry.get("cwd") or ""), len(content), skills) if skills else None


def _first(log: Path) -> Listing | None:
    try:
        with open(log, "rb") as f:
            while f.tell() < SEARCH_BYTES and (line := f.readline(LINE_BYTES)):
                if found := parse(line):
                    return found
    except OSError:
        pass
    return None


class Listings:
    """Finds the newest chat's list. The start of a log never changes, so each log is read once."""

    def __init__(self, logs: Path) -> None:
        self.logs = logs
        self._read: dict[Path, Listing] = {}

    def newest(self) -> Listing | None:
        """The newest list of the usual size. A model with a small memory gets a much shorter list, which would make the
        skills look worse off than they are in ordinary chats."""
        dated = []
        for log in self.logs.glob("*/*.jsonl"):
            try:
                dated.append((log.stat().st_mtime, log))
            except OSError:
                continue                    # removed while we looked
        newest = [log for _, log in sorted(dated, reverse=True)[:NEWEST_LOGS]]
        self._read = {log: found for log in newest if (found := self._read.get(log) or _first(log))}
        biggest = max((x.size for x in self._read.values()), default=0)
        usual = [x for x in self._read.values() if x.size * 2 >= biggest]
        return max(usual, key=lambda x: x.seen_at, default=None)
