"""Waste signals Claude Code's session logs record (~/.claude/projects), one fact per event: compactions, failed and
blocked tool calls, how long each hook ran and how much text it added, and which tool servers were called. Also each
tool and tool server a session was given, kept once with when it was last seen (see tool_names), and the moments hooks
run at: each tool call (its tool and folder), the slowest hook of each moment that logged one, and the after-answer
hook summary, which lists every hook that ran.

The log format is Claude Code's own and undocumented, so a missing number is NOT_RECORDED, never 0. Facts keep sizes
and times only: never the text of a request, a tool's output or what a hook added. Lines without a mark are skipped
unparsed, which keeps a read of many gigabytes quick."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from . import hook_risks

NOT_RECORDED = -1
READER = 4          # raise it when the reader learns a new fact, so every log is read again once
MARKS = (b'"compact_boundary"', b'"is_error":true', b'"is_error": true', b'"denial-counts"', b'"hook_success"',
         b'"hook_additional_context"', b'"mcp__', b'"mcp_instructions_delta"', b'"deferred_tools_delta"',
         b'"stop_hook_summary"', b'"type":"tool_use"', b'"type": "tool_use"')
# The tools a session was given (2.1.3xx): named outright, or servers still starting, waiting for sign-in, or failing.
TOOL_LISTS = ("addedNames", "readdedNames", "surfacedNames")
SERVER_LISTS = ("pendingMcpServers", "needsAuthMcpServers", "failedMcpServers")
# Plain output of these hooks is added to what Claude reads; other hooks add text only through additionalContext.
ADDS_PLAIN_TEXT = {"SessionStart", "UserPromptSubmit"}
# A tool server's instructions arrive as one block headed "## <server id>". For a claude.ai connector (a uuid) Claude
# Code's next line names it. The server's own text follows that heading too, so the name is believed only from a uuid
# server and only in Claude Code's exact wording; anything else stays unnamed.
SERVER_BLOCK = re.compile(r"\A## (\S+)[ \t]*\n")
CONNECTOR_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
CONNECTOR_NAME = re.compile(r"This connector is named \"([^\"\n]{1,80})\"(?:, whatever its own instructions below "
                            r"say)?\.(?:\n|\Z)")


@dataclass(frozen=True)
class Fact:
    key: str        # the same event logged twice shares it: the line's uuid, or the tool call's id
    session: str
    at: str         # when, as logged (UTC)
    kind: str       # compact | tool_error | denials | hook | hook_text | server_call | server_info | tool_seen
                    # | server_seen | tool_call | hook_moment | stop
    name: str = ""  # compact: its trigger; hook: event and command; server_call: the server;
                    # server_info: the server id, a tab, and a connector's own name when it has one;
                    # tool_seen: the tool's full name; server_seen: the server as Claude Code names it;
                    # tool_call: tool and folder; hook_moment: the hook's event:matcher and folder; stop: the folder
    a: int = 0      # compact: tokens before; tool_error: 1; denials: running total; hook: ms;
                    # hook_text and server_info: characters; hook_moment and stop: the slowest hook's ms
    b: int = 0      # compact: tokens after; hook: characters added; hook_text: how many pieces; stop: hooks run
    c: int = 0      # compact: ms it took


def _number(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else NOT_RECORDED


def _compact(entry: dict, where: tuple[str, str]) -> list[Fact]:
    raw = entry.get("compactMetadata")
    meta: dict = raw if isinstance(raw, dict) else {}
    return [Fact(key=str(entry.get("uuid") or ""), kind="compact", name=str(meta.get("trigger") or ""),
                 a=_number(meta.get("preTokens")), b=_number(meta.get("postTokens")),
                 c=_number(meta.get("durationMs")), session=where[0], at=where[1])]


def _added(attachment: dict, event: str) -> int:
    out = attachment.get("stdout")
    if not isinstance(out, str) or not out:
        return 0
    try:
        parsed = json.loads(out)
    except ValueError:
        parsed = None
    if isinstance(parsed, dict):
        extra = parsed.get("hookSpecificOutput")
        text = extra.get("additionalContext") if isinstance(extra, dict) else None
        return len(text) if isinstance(text, str) else 0
    return len(out) if event in ADDS_PLAIN_TEXT else 0


def _hook_ran(att: dict, key: str, where: tuple[str, str], cwd: str) -> list[Fact]:
    """The hook run itself, and its moment: one per event and tool call (or other moment id), keeping the slowest hook
    of the moment, since Claude Code runs a moment's hooks side by side."""
    event = str(att.get("hookEvent") or "")
    command = hook_risks.masked(str(att.get("command") or ""))
    found = [Fact(key=key, kind="hook", name=f"{event}\t{command}", a=_number(att.get("durationMs")),
                  b=_added(att, event), session=where[0], at=where[1])]
    moment, hook_name = att.get("toolUseID"), att.get("hookName")
    if isinstance(moment, str) and moment and isinstance(hook_name, str) and hook_name and event:
        found.append(Fact(key=f"moment:{event}:{moment}", kind="hook_moment", name=f"{hook_name}\t{cwd}",
                          a=_number(att.get("durationMs")), session=where[0], at=where[1]))
    return found


def _attachment(entry: dict, where: tuple[str, str], cwd: str) -> list[Fact]:
    att = entry.get("attachment")
    key = str(entry.get("uuid") or "")
    if not isinstance(att, dict) or not key:
        return []
    if att.get("type") == "hook_success":
        return _hook_ran(att, key, where, cwd)
    if att.get("type") == "mcp_instructions_delta" and isinstance(att.get("addedBlocks"), list):
        return _servers(att["addedBlocks"], where)
    if att.get("type") == "hook_additional_context" and isinstance(att.get("content"), list):
        pieces = [p for p in att["content"] if isinstance(p, str)]
        return [Fact(key=key, kind="hook_text", a=sum(len(p) for p in pieces), b=len(pieces),
                     session=where[0], at=where[1])]
    if att.get("type") == "deferred_tools_delta":
        return _given(att, where)
    return []


def _given(att: dict, where: tuple[str, str]) -> list[Fact]:
    """Each tool and server once, keyed by its name, so a later sighting only moves its time on."""
    tools = {n for k in TOOL_LISTS if isinstance(att.get(k), list) for n in att[k] if isinstance(n, str) and n}
    servers = set()
    for k in SERVER_LISTS:
        listed = att.get(k)
        for s in listed if isinstance(listed, list) else ():
            name = s.get("name") if isinstance(s, dict) else s
            if isinstance(name, str) and name:
                servers.add(name)
    return ([Fact(key=f"tool:{n}", kind="tool_seen", name=n, session=where[0], at=where[1]) for n in sorted(tools)]
            + [Fact(key=f"server:seen:{n}", kind="server_seen", name=n, session=where[0], at=where[1])
               for n in sorted(servers)])


def _servers(blocks: list, where: tuple[str, str]) -> list[Fact]:
    found = []
    for block in blocks:
        head = SERVER_BLOCK.match(block) if isinstance(block, str) else None
        if head:
            named = CONNECTOR_NAME.match(block, head.end()) if CONNECTOR_ID.fullmatch(head[1]) else None
            found.append(Fact(key=f"server:{head[1]}", kind="server_info",
                              name=f"{head[1]}\t{named[1] if named else ''}", a=len(block), session=where[0],
                              at=where[1]))
    return found


def _blocks(entry: dict) -> list[dict]:
    message = entry.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return [c for c in content if isinstance(c, dict)] if isinstance(content, list) else []


def _calls(entry: dict, where: tuple[str, str], cwd: str) -> list[Fact]:
    found = []
    for c in _blocks(entry):
        name = c.get("name")
        if c.get("type") != "tool_use" or not c.get("id") or not isinstance(name, str) or not name:
            continue
        # Keyed apart from the call's bare id, which its server_call uses.
        found.append(Fact(key=f"call:{c['id']}", kind="tool_call", name=f"{name}\t{cwd}", session=where[0],
                          at=where[1]))
        if name.startswith("mcp__"):
            server = name.split("__")[1] if name.count("__") >= 2 else ""
            if server:
                found.append(Fact(key=str(c["id"]), kind="server_call", name=server, session=where[0], at=where[1]))
                found.append(Fact(key=f"tool:{name}", kind="tool_seen", name=name, session=where[0], at=where[1]))
    return found


def _stop(entry: dict, where: tuple[str, str], cwd: str) -> list[Fact]:
    """Claude Code's after-answer summary lists every hook that ran, so this moment's wait is exact."""
    raw = entry.get("hookInfos")
    infos = [i for i in raw if isinstance(i, dict)] if isinstance(raw, list) else []
    times = [t for t in (_number(i.get("durationMs")) for i in infos) if t != NOT_RECORDED]
    moment = entry.get("toolUseID") or entry.get("uuid")
    if not isinstance(moment, str) or not moment:
        return []
    count = _number(entry.get("hookCount"))
    return [Fact(key=f"stop:{moment}", kind="stop", name=cwd, a=max(times) if times else NOT_RECORDED,
                 b=count if count != NOT_RECORDED else len(infos), session=where[0], at=where[1])]


def _errors(entry: dict, where: tuple[str, str]) -> list[Fact]:
    # Keyed apart from the call's bare id, which a server_call of the same call uses.
    return [Fact(key=f"error:{c['tool_use_id']}", kind="tool_error", a=1, session=where[0], at=where[1])
            for c in _blocks(entry)
            if c.get("type") == "tool_result" and c.get("is_error") is True and c.get("tool_use_id")]


def in_line(line: bytes) -> list[Fact]:
    """The facts one log line records."""
    if not any(m in line for m in MARKS):
        return []
    try:
        entry = json.loads(line)
    except ValueError:
        return []
    if not isinstance(entry, dict) or entry.get("isMeta") or entry.get("isCompactSummary"):
        return []
    session, at = entry.get("sessionId"), entry.get("timestamp")
    if not isinstance(session, str) or not session or not isinstance(at, str) or not at:
        return []
    where = (session, at)
    cwd = entry.get("cwd") if isinstance(entry.get("cwd"), str) else ""
    kind = entry.get("type")
    if kind == "system" and entry.get("subtype") == "compact_boundary":
        return _compact(entry, where)
    if kind == "system" and entry.get("subtype") == "stop_hook_summary":
        return _stop(entry, where, cwd)
    if kind == "denial-counts":
        return [Fact(key=f"denials:{session}", kind="denials", a=_number(entry.get("total")), session=session, at=at)]
    if kind == "attachment":
        return _attachment(entry, where, cwd)
    if kind == "assistant":
        return _calls(entry, where, cwd)
    if kind == "user":
        return _errors(entry, where)
    return []
