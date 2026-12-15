"""Test one MCP server as Claude Code would start it: do the handshake, list its tools, estimate its context cost.

The caller passes one server's config exactly as Claude Code stores it (`type`, `command`, `args`, `env`, `url`,
`headers`); `${VAR}` and `${VAR:-default}` are expanded the way Claude Code does. Handshake: `initialize`
(revision 2025-11-25 and earlier, what most servers speak), and when a server rejects it, the stateless revision
2026-07-28 (`server/discover`, the version in every request's `_meta`). A stdio server runs with no console
window and its whole process tree is killed afterwards (see mcp_transport). Error text never carries a configured
env or header value. Nothing is stored: the caller keeps the result if it wants it.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from typing import Mapping

from . import mcp_transport
from .mcp_transport import FAILED, NEEDS_SIGN_IN, OK, TIMED_OUT, RpcError, Stop

__all__ = ["OK", "FAILED", "NEEDS_SIGN_IN", "TIMED_OUT", "ToolInfo", "ProbeResult", "probe", "build_result",
           "estimate_tokens", "tokens_loaded"]

LEGACY_VERSION, MODERN_VERSION = "2025-11-25", "2026-07-28"
CLIENT_INFO = {"name": "skillcheck", "version": "0.1.0"}
DEFAULT_TIMEOUT = 10.0
_ERROR_LIMIT = 600
_MCP = "io.modelcontextprotocol/"


def estimate_tokens(text: str) -> int:
    """An ESTIMATE, not a count: about four characters per token, the usual rule of thumb for English and JSON.
    Good for comparing servers with each other, not for an exact budget."""
    return (len(text) + 3) // 4


@dataclass(frozen=True)
class ToolInfo:
    name: str
    description: str
    schema_json: str            # the input schema as compact JSON text, so the result stays immutable
    always_load: bool           # the tool's `_meta["anthropic/alwaysLoad"]`

    @property
    def input_schema(self) -> dict:
        return json.loads(self.schema_json)


@dataclass(frozen=True)
class ProbeResult:
    status: str                 # OK | FAILED | NEEDS_SIGN_IN | TIMED_OUT
    latency_ms: int
    error: str = ""
    server_name: str = ""
    server_version: str = ""
    protocol_version: str = ""
    instructions: str = ""
    tools: tuple[ToolInfo, ...] = ()
    at_start: int = 0           # estimated tokens with tool search on: tool names + server instructions
    all_tools: int = 0          # estimated tokens with every tool loaded: instructions + names, descriptions, schemas


def build_result(status: str, latency_ms: int, *, instructions: str = "", tools: tuple[ToolInfo, ...] = (),
                 **info: str) -> ProbeResult:
    """A ProbeResult with both estimates worked out from its instructions and tools."""
    base = estimate_tokens(instructions)
    return ProbeResult(status, latency_ms, instructions=instructions, tools=tools, **info,
                       at_start=base + sum(estimate_tokens(t.name) for t in tools),
                       all_tools=base + sum(estimate_tokens(t.name + t.description + t.schema_json) for t in tools))


def tokens_loaded(result: ProbeResult, enable_tool_search: str | None = None, server_always_load: bool | None = None,
                  *, tool_tokens_all_servers: int | None = None, context_window: int = 200_000) -> int:
    """Estimated tokens this server adds to a session at start, per Claude Code's tool search rules
    (code.claude.com/docs/en/mcp.md). `enable_tool_search` is the ENABLE_TOOL_SEARCH value (None when unset);
    `server_always_load` is the server's `alwaysLoad` setting (None when absent). Under `auto` / `auto:N` every
    tool loads while all servers' tools together (`tool_tokens_all_servers`, this server's alone when None) stay
    under N% (default 10) of the context window. Otherwise tools are deferred: names and instructions only, plus
    the full definition of each tool marked `anthropic/alwaysLoad` unless the server sets `alwaysLoad: false`.
    Not modelled: models and platforms where Claude Code turns tool search off on its own."""
    mode = (enable_tool_search or "").strip().lower()
    if mode == "false" or server_always_load is True:
        return result.all_tools
    if mode.startswith("auto"):
        total = result.all_tools if tool_tokens_all_servers is None else tool_tokens_all_servers
        if total < context_window * _auto_percent(mode) / 100:
            return result.all_tools
    if server_always_load is False:
        return result.at_start
    return result.at_start + sum(estimate_tokens(t.description + t.schema_json) for t in result.tools if t.always_load)


def _auto_percent(mode: str) -> float:
    _, _, n = mode.partition(":")
    try:
        return min(max(float(n), 0.0), 100.0) if n else 10.0
    except ValueError:
        return 10.0


# ---------------------------------------------------------------- config
_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def _expand(value: object) -> str:
    """`${VAR}` and `${VAR:-default}` as Claude Code expands them; an unset variable with no default stays as is."""
    def sub(m: re.Match) -> str:
        if m.group(1) in os.environ:
            return os.environ[m.group(1)]
        return m.group(2) if m.group(2) is not None else m.group(0)
    return _VAR.sub(sub, str(value))


@dataclass(frozen=True)
class _Settings:
    kind: str
    command: tuple[str, ...]
    env: Mapping[str, str]
    url: str
    headers: Mapping[str, str]
    secrets: tuple[str, ...]    # each configured env / header value and each word of it, longest first


def _settings(config: Mapping) -> _Settings:
    kind = str(config.get("type") or ("stdio" if config.get("command") else "http")).lower()
    command = tuple(_expand(a) for a in [config.get("command") or "", *(config.get("args") or [])])
    env = {str(k): _expand(v) for k, v in (config.get("env") or {}).items()}
    headers = {str(k): _expand(v) for k, v in (config.get("headers") or {}).items()}
    pieces = {p for v in [*env.values(), *headers.values()] for p in (v, *v.split()) if len(p) >= 4}
    return _Settings(kind, command, env, _expand(config.get("url") or ""), headers,
                     tuple(sorted(pieces, key=len, reverse=True)))


def _clean(text: str, secrets: tuple[str, ...]) -> str:
    """Hide the secrets first, then trim, so a secret cut in half can't slip through."""
    for secret in secrets:
        text = text.replace(secret, "***")
    text = text.strip()
    return text if len(text) <= _ERROR_LIMIT else text[:_ERROR_LIMIT - 1] + "…"


# ---------------------------------------------------------------- probe
def probe(config: Mapping, *, timeout: float = DEFAULT_TIMEOUT, cwd: str | None = None) -> ProbeResult:
    """Start or call one configured MCP server, list its tools, and end it. Never raises for server trouble:
    the outcome is in the result's status and error. `cwd` is where a stdio server starts (the project)."""
    started = time.monotonic()
    deadline = started + timeout
    s = _settings(config)
    info: dict = {}
    tools: list[ToolInfo] = []
    status, error = OK, ""
    try:
        if s.kind == "stdio":
            with mcp_transport.stdio(s.command, s.env, cwd, deadline) as rpc:
                info, tools = _converse(rpc)
        else:
            with mcp_transport.remote(s.kind, s.url, s.headers, deadline) as rpc:
                info, tools = _converse(rpc)
    except Stop as e:
        status, error = e.status, str(e)
        if status == TIMED_OUT:
            error = f"no answer within {timeout:g} s" + error.removeprefix("no answer in time")
    except Exception as e:      # a config it can't use: a malformed url, a header value with a newline in it
        status, error = FAILED, f"the server's settings could not be used ({type(e).__name__}: {e})"
    latency = int((time.monotonic() - started) * 1000)
    return build_result(status, latency, instructions=info.get("instructions", ""), tools=tuple(tools),
                        error=_clean(error, s.secrets), server_name=info.get("name", ""),
                        server_version=info.get("version", ""), protocol_version=info.get("protocol", ""))


def _converse(rpc) -> tuple[dict, list[ToolInfo]]:
    try:
        info = _initialize(rpc)
    except RpcError as legacy:
        if not rpc.can_discover:
            raise
        try:
            info = _discover(rpc)
        except RpcError as modern:
            raise RpcError(f"initialize: {legacy}; server/discover: {modern}") from None
    return info, _list_tools(rpc)


def _dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _info(server: dict, instructions: object, protocol: str) -> dict:
    return {"name": str(server.get("name") or ""), "version": str(server.get("version") or ""),
            "instructions": str(instructions or ""), "protocol": protocol}


def _initialize(rpc) -> dict:
    r = rpc.request("initialize", {"protocolVersion": LEGACY_VERSION, "capabilities": {}, "clientInfo": CLIENT_INFO})
    rpc.version = str(r.get("protocolVersion") or LEGACY_VERSION)
    rpc.notify("notifications/initialized")
    return _info(_dict(r.get("serverInfo")), r.get("instructions"), rpc.version)


def _modern_meta() -> dict:
    return {_MCP + "protocolVersion": MODERN_VERSION, _MCP + "clientInfo": CLIENT_INFO,
            _MCP + "clientCapabilities": {}}


def _discover(rpc) -> dict:
    rpc.version, rpc.modern = MODERN_VERSION, True
    r = rpc.request("server/discover", {"_meta": _modern_meta()})
    return _info(_dict(_dict(r.get("_meta")).get(_MCP + "serverInfo")), r.get("instructions"), MODERN_VERSION)


def _list_tools(rpc) -> list[ToolInfo]:
    tools: list[ToolInfo] = []
    cursor, seen = None, set()
    while True:
        params: dict = {"cursor": cursor} if cursor else {}
        if rpc.modern:
            params["_meta"] = _modern_meta()
        r = rpc.request("tools/list", params)
        tools += [_tool(t) for t in r.get("tools") or [] if isinstance(t, dict)]
        cursor = r.get("nextCursor")
        if not cursor or cursor in seen:        # a server repeating a cursor would loop forever
            return tools
        seen.add(cursor)


def _tool(t: dict) -> ToolInfo:
    return ToolInfo(str(t.get("name") or ""), str(t.get("description") or ""),
                    json.dumps(t.get("inputSchema") or {}, separators=(",", ":"), ensure_ascii=False),
                    _dict(t.get("_meta")).get("anthropic/alwaysLoad") is True)
