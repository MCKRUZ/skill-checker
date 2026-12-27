"""A short summary of one Claude Code session, built on this PC, for grading whether the job got done.

It keeps only what you asked (the first and last few prompts) and how Claude answered at the end, plus counts. Tool
output never goes in: it is the largest part and the part a web page or file could have written. Reminders the
harness added, meta lines, compaction summaries and side agents are left out, keys spotted in the text are masked,
and the whole summary has a fixed size. Nothing here is stored: the grade is."""
from __future__ import annotations

import json
import re
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from .hook_risks import masked

PROMPTS_EACH_END = 3
LAST_ANSWERS = 2
MAX_PIECE_CHARS = 2_000
MAX_CHARS = 24_000
_REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
_SKIP = ("isMeta", "isCompactSummary", "isSidechain", "isVisibleInTranscriptOnly")
# Lines the app writes as the person: task notices, CI events, news of other sessions, shell input and output, command
# output, and the notes it leaves when a turn is stopped or the app is closed. The brief a side session starts from
# stays in, whoever wrote it: it says what the job is.
_NOT_TYPED = re.compile(r"\s*(?:<(?:task-notification|ci-monitor-event|side-sessions-event|cross-session-message|"
                        r"bash-input|bash-stdout|bash-stderr|"
                        r"local-command-stdout|local-command-stderr|local-command-caveat)(?:\s[^>]*)?>"
                        r"|\[Request interrupted by user(?: for tool use)?\]\s*$"
                        r"|The app was quit while you were working\. Please continue from where you left off\.\s*$)")
_COMMAND_TAG = re.compile(r"</?command-(?:name|message|args)>")


@dataclass
class Digest:
    prompts: int = 0
    tool_calls: int = 0
    tool_errors: int = 0
    compactions: int = 0
    first: list[str] = field(default_factory=list)
    last: deque = field(default_factory=lambda: deque(maxlen=PROMPTS_EACH_END))
    answers: deque = field(default_factory=lambda: deque(maxlen=LAST_ANSWERS))

    def text(self) -> str:
        """The summary as Claude reads it, at most MAX_CHARS long."""
        parts = [f"Prompts: {self.prompts}. Tool calls: {self.tool_calls}, of which failed: {self.tool_errors}. "
                 f"Times the conversation was squeezed down to fit: {self.compactions}."]
        parts += [f"[first prompt {i}] {p}" for i, p in enumerate(self.first, 1)]
        if self.prompts > PROMPTS_EACH_END * 2:
            parts.append(f"[... {self.prompts - PROMPTS_EACH_END * 2} prompts not shown ...]")
        parts += [f"[late prompt] {p}" for p in self.last]
        parts += [f"[Claude near the end] {a}" for a in self.answers]
        return masked("\n\n".join(parts))[:MAX_CHARS]


def _clean(text: str) -> str:
    text = _REMINDER.sub("", text).strip()
    return text[:MAX_PIECE_CHARS] + (" [...]" if len(text) > MAX_PIECE_CHARS else "")


def _texts(content: object) -> list[str]:
    if isinstance(content, str):
        return [content]
    return [c["text"] for c in content if isinstance(c, dict) and c.get("type") == "text"
            and isinstance(c.get("text"), str)] if isinstance(content, list) else []


def _typed(entry: dict) -> bool:
    """Whether the person wrote this line. Newer logs say where a line came from; older ones don't, so a line
    without that is judged by its text."""
    origin = entry.get("origin")
    if isinstance(origin, dict) and origin.get("kind") != "human":
        return False
    return entry.get("promptSource") != "system"


def _take(entry: dict, d: Digest) -> None:
    kind, message = entry.get("type"), entry.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if kind == "system" and entry.get("subtype") == "compact_boundary":
        d.compactions += 1
    elif kind == "user" and isinstance(content, list) and any(
            isinstance(c, dict) and c.get("type") == "tool_result" for c in content):
        d.tool_errors += sum(1 for c in content if isinstance(c, dict) and c.get("is_error") is True)
    elif kind == "user" and _typed(entry):
        text = _clean(_COMMAND_TAG.sub(" ", "\n".join(_texts(content))))
        if text and not _NOT_TYPED.match(text):
            d.prompts += 1
            (d.first if len(d.first) < PROMPTS_EACH_END else d.last).append(text)
    elif kind == "assistant" and isinstance(content, list):
        d.tool_calls += sum(1 for c in content if isinstance(c, dict) and c.get("type") == "tool_use")
        text = _clean("\n".join(_texts(content)))
        if text:
            d.answers.append(text)


def read(path: Path) -> Digest:
    """The session's summary. A line that can't be read is skipped."""
    d = Digest()
    with path.open("rb") as f:
        for raw in f:
            try:
                entry = json.loads(raw)
            except ValueError:
                continue
            if isinstance(entry, dict) and not any(entry.get(k) is True for k in _SKIP):
                _take(entry, d)
    return d
