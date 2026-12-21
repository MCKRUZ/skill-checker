"""The tokens each of Claude's replies used, and the names sessions were given, as Claude Code's session logs record
them (~/.claude/projects).

Claude Code logs one reply over several lines (one per content block), each carrying the same usage, so a reply is
known by its message id and request id and counted once wherever it appears. A helper agent's log names the session
that started it, so its replies count for that session."""
from __future__ import annotations

import json
from dataclasses import dataclass

from .model_prices import HAIKU_LONG_PROMPT, Tokens

USAGE_MARK = b'"usage"'
TITLE_MARK = b'-title"'
TITLE_KINDS = {"custom-title": ("custom", "customTitle"), "ai-title": ("ai", "aiTitle")}
NOT_A_MODEL = "<synthetic>"      # Claude Code's own placeholder replies, which no model wrote
READER = 2                       # raised when the reading changes, so every log is read again (2: cache-write total)


@dataclass(frozen=True)
class Reply:
    key: str           # message id and request id: the copies of one reply share it
    session: str
    at: str            # when, as logged (UTC)
    cwd: str
    model: str
    tokens: Tokens
    speed: str
    geo: str
    agent: bool        # written by a helper agent of the session

    @property
    def long(self) -> bool:
        return self.tokens.prompt > HAIKU_LONG_PROMPT


@dataclass(frozen=True)
class Title:
    session: str
    kind: str          # custom (the user named it) | ai (Claude Code named it)
    text: str


def _count(value: object) -> int:
    return value if isinstance(value, int) and value > 0 else 0


def _tokens(usage: dict) -> Tokens:
    """The total written to the cache counts in full. About 1 reply in 100 has a split by lifetime that names fewer
    tokens than that total; the part it leaves out counts at the dearer one-hour rate, as the box's relay does."""
    written, split = _count(usage.get("cache_creation_input_tokens")), usage.get("cache_creation")
    if not isinstance(split, dict):
        five, hour = written, 0
    else:
        five, hour = _count(split.get("ephemeral_5m_input_tokens")), _count(split.get("ephemeral_1h_input_tokens"))
        if written:
            five = min(five, written)
            hour = written - five
    return Tokens(input=_count(usage.get("input_tokens")), output=_count(usage.get("output_tokens")),
                  cache_read=_count(usage.get("cache_read_input_tokens")), cache_5m=five, cache_1h=hour)


def _reply(entry: dict) -> Reply | None:
    message = entry.get("message")
    if not isinstance(message, dict):
        return None
    usage, model = message.get("usage"), message.get("model")
    session, at = entry.get("sessionId"), entry.get("timestamp")
    if not isinstance(usage, dict) or not isinstance(model, str) or model == NOT_A_MODEL or entry.get("isApiErrorMessage"):
        return None
    if not isinstance(session, str) or not session or not isinstance(at, str) or not at:
        return None
    tokens = _tokens(usage)
    if not tokens.total:
        return None
    key = f"{message.get('id') or entry.get('uuid') or ''}:{entry.get('requestId') or ''}"
    return Reply(key=key, session=session, at=at, cwd=str(entry.get("cwd") or ""), model=model, tokens=tokens,
                 speed=str(usage.get("speed") or "standard"), geo=str(usage.get("inference_geo") or ""),
                 agent=bool(entry.get("isSidechain")))


def _title(entry: dict) -> Title | None:
    kind, field = TITLE_KINDS.get(str(entry.get("type")), (None, None))
    text, session = entry.get(field) if field else None, entry.get("sessionId")
    if kind is None or not isinstance(text, str) or not text.strip() or not isinstance(session, str) or not session:
        return None
    return Title(session=session, kind=kind, text=text.strip()[:200])


def in_line(line: bytes) -> list[Reply | Title]:
    """The reply or session name one log line records. Lines without either mark are skipped unparsed, which keeps a
    read of many gigabytes quick."""
    is_reply, is_title = USAGE_MARK in line and b'"assistant"' in line, TITLE_MARK in line
    if not is_reply and not is_title:
        return []
    try:
        entry = json.loads(line)
    except ValueError:
        return []
    if not isinstance(entry, dict):
        return []
    found = _reply(entry) if is_reply and entry.get("type") == "assistant" else _title(entry) if is_title else None
    return [found] if found else []
