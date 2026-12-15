"""How mcp_probe reaches an MCP server: JSON-RPC over a stdio child, Streamable HTTP, or the older HTTP+SSE
transport. Each opens with a context manager that yields an object with `request(method, params) -> result`,
`notify(method, params)`, and the `modern` / `version` / `can_discover` attributes the handshake sets and reads.
Every failure surfaces as one of the Stop exceptions, which carry the probe's status."""
from __future__ import annotations

import contextlib
import http.client
import json
import queue
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import IO, Generator, Iterator, Mapping, cast

from . import runner

OK, FAILED, NEEDS_SIGN_IN, TIMED_OUT = "ok", "failed", "needs_sign_in", "timed_out"
_STDERR_KEEP, _BODY_LIMIT = 400, 8 * 1024 * 1024


class Stop(Exception):
    status = FAILED


class Failed(Stop):
    pass


class RpcError(Failed):
    """The server (or its HTTP layer) refused a request."""


class TimedOut(Stop):
    status = TIMED_OUT


class NeedsSignIn(Stop):
    status = NEEDS_SIGN_IN


def time_left(deadline: float) -> float:
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimedOut("no answer in time")
    return left


def _message(method: str, params: dict | None, rid: int | None = None) -> dict:
    msg: dict = {"jsonrpc": "2.0", "method": method}
    if rid is not None:
        msg["id"] = rid
    if params is not None:
        msg["params"] = params
    return msg


def _result_of(msg: dict) -> dict:
    error = msg.get("error")
    if isinstance(error, dict):
        raise RpcError(f"{error.get('message') or 'error'} ({error.get('code')})")
    result = msg.get("result")
    return result if isinstance(result, dict) else {}


def _answers(msg: object, rid: int) -> bool:
    return isinstance(msg, dict) and msg.get("id") == rid and "method" not in msg


# ---------------------------------------------------------------- stdio
@contextlib.contextmanager
def stdio(command: tuple[str, ...], env: Mapping[str, str], cwd: str | None, deadline: float) -> Generator[_Stdio, None, None]:
    """A stdio server started through runner.conversation (no window, killed with its whole tree afterwards).
    A failure's text ends with what the server printed to stderr."""
    if not command or not command[0]:
        raise Failed("no command configured")
    try:
        with runner.conversation(list(command), cwd=cwd, env=dict(env)) as proc:
            rpc = _Stdio(proc, deadline)
            try:
                yield rpc
            except Stop as e:
                raise type(e)(rpc.with_stderr(str(e))) from None
    except OSError as e:
        raise Failed(f"could not start {command[0]}: {e}") from None


class _Stdio:
    can_discover, modern, version = True, False, ""

    def __init__(self, proc: subprocess.Popen, deadline: float):
        self.proc, self.deadline, self.rid = proc, deadline, 0
        self.stdin = cast(IO[bytes], proc.stdin)
        self.lines: queue.Queue = queue.Queue()
        self.err = bytearray()
        threading.Thread(target=self._pump, args=(proc.stdout,), daemon=True).start()
        self.err_thread = threading.Thread(target=self._pump_err, args=(proc.stderr,), daemon=True)
        self.err_thread.start()

    def _pump(self, stream: IO[bytes]) -> None:
        for raw in iter(stream.readline, b""):
            self.lines.put(raw)
        self.lines.put(None)

    def _pump_err(self, stream: IO[bytes]) -> None:
        for raw in iter(stream.readline, b""):
            self.err += raw
            del self.err[:-64 * 1024]

    def with_stderr(self, text: str) -> str:
        if self.proc.poll() is not None:
            self.err_thread.join(2)             # let it read what the server printed before it exited
        err = self.err.decode("utf-8", "replace").strip()
        return f"{text}\n{err[-_STDERR_KEEP:]}" if err else text

    def _send(self, msg: dict) -> None:
        try:
            self.stdin.write(json.dumps(msg).encode("utf-8") + b"\n")
            self.stdin.flush()
        except OSError:
            raise self._ended() from None

    def _ended(self) -> Failed:
        try:
            return Failed(f"the server exited with code {self.proc.wait(2)}")
        except subprocess.TimeoutExpired:
            return Failed("the server closed its output")

    def notify(self, method: str, params: dict | None = None) -> None:
        self._send(_message(method, params))

    def request(self, method: str, params: dict) -> dict:
        self.rid += 1
        self._send(_message(method, params, self.rid))
        while True:
            try:
                raw = self.lines.get(timeout=time_left(self.deadline))
            except queue.Empty:
                raise TimedOut("no answer in time") from None
            if raw is None:
                raise self._ended()
            try:
                msg = json.loads(raw)
            except ValueError:
                continue                        # a banner or log line on stdout
            if _answers(msg, self.rid):
                return _result_of(msg)
            if isinstance(msg, dict) and "method" in msg and "id" in msg:      # the server asks us something
                self._send({"jsonrpc": "2.0", "id": msg["id"], **(
                    {"result": {}} if msg["method"] == "ping" else
                    {"error": {"code": -32601, "message": "Method not found"}})})


# ---------------------------------------------------------------- http
@contextlib.contextmanager
def remote(kind: str, url: str, headers: Mapping[str, str], deadline: float) -> Generator[_Http | _LegacySse, None, None]:
    """A server reached over HTTP: `kind` "http" (Streamable HTTP) or "sse" (the older HTTP+SSE transport)."""
    if kind not in ("http", "sse"):
        raise Failed(f"testing {kind} servers is not supported")
    if _origin(url)[0] not in ("http", "https"):
        raise Failed("the server's url must start with http:// or https://")
    rpc = None
    try:
        rpc = (_LegacySse if kind == "sse" else _Http)(url, headers, deadline)
        yield rpc
    except TimeoutError:
        raise TimedOut("no answer in time") from None
    except (OSError, http.client.HTTPException) as e:
        # A dropped connection, or a reply that breaks HTTP itself (seen: Avast Web Shield rewriting localhost
        # replies to claim a chunked body it doesn't send).
        raise Failed(f"the server's reply could not be read ({type(e).__name__}: {e})") from None
    finally:
        if rpc:
            rpc.close()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is never followed: urllib would resend the request, sign-in header included, to wherever the
    server points, another host or a service on this network."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parts = urllib.parse.urlsplit(newurl)
        raise Failed(f"the server sent the request on to {parts.scheme}://{parts.netloc} (HTTP {code}); skillcheck "
                     "doesn't follow a redirect, which would send the server's sign-in header there too")


_OPENER = urllib.request.build_opener(_NoRedirect)


def _open(request: urllib.request.Request, deadline: float):
    try:
        return _OPENER.open(request, timeout=time_left(deadline))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403) or e.headers.get("WWW-Authenticate"):
            raise NeedsSignIn(f"the server asks to sign in (HTTP {e.code})") from None
        body: object = e.read(2000).decode("utf-8", "replace") if e.fp else ""
        try:
            body = json.loads(cast(str, body))["error"]["message"]
        except (ValueError, KeyError, TypeError):
            pass
        raise RpcError(f"HTTP {e.code}: {' '.join(str(body).split())[:300]}") from None
    except urllib.error.URLError as e:
        if isinstance(e.reason, TimeoutError):
            raise TimedOut("no answer in time") from None
        raise Failed(f"could not connect: {e.reason}") from None


def _sse_events(resp, deadline: float) -> Iterator[tuple[str, str]]:
    """(event, data) pairs from a text/event-stream, read line by line: the stream may never close."""
    event, data = "", []
    while True:
        time_left(deadline)
        raw = resp.readline()
        if not raw:
            return
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if line.startswith("data:"):
            data.append(line[5:].removeprefix(" "))
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif not line and data:
            yield event or "message", "\n".join(data)
            event, data = "", []


def _answer_in(events: Iterator[tuple[str, str]], rid: int) -> dict:
    for _, data in events:
        try:
            msg = json.loads(data)
        except ValueError:
            continue
        if _answers(msg, rid):
            return _result_of(msg)
    raise Failed("the server closed its event stream without answering")


class _Http:
    """Streamable HTTP: every message is a POST; an answer comes back as JSON or as an event stream."""
    can_discover, modern, version = True, False, ""

    def __init__(self, url: str, headers: Mapping[str, str], deadline: float):
        self.url, self.headers, self.deadline, self.rid, self.session = url, dict(headers), deadline, 0, ""

    def _post(self, msg: dict):
        headers = {**self.headers, "Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream"}
        if self.version:
            headers["MCP-Protocol-Version"] = self.version
        if self.modern:
            headers["Mcp-Method"] = msg["method"]
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        data = json.dumps(msg).encode("utf-8")
        resp = _open(urllib.request.Request(self.url, data, headers, method="POST"), self.deadline)
        self.session = resp.headers.get("Mcp-Session-Id") or self.session
        return resp

    def notify(self, method: str, params: dict | None = None) -> None:
        self._post(_message(method, params)).close()

    def request(self, method: str, params: dict) -> dict:
        self.rid += 1
        with self._post(_message(method, params, self.rid)) as resp:
            if resp.headers.get_content_type() == "text/event-stream":
                return _answer_in(_sse_events(resp, self.deadline), self.rid)
            try:
                msg = json.loads(resp.read(_BODY_LIMIT) or b"{}")
            except ValueError:
                raise Failed("the server's answer is not JSON") from None
        if not _answers(msg, self.rid):
            raise Failed("the server's answer does not match the request")
        return _result_of(msg)

    def close(self) -> None:
        if self.session:                        # end the session, as the spec asks; how that goes doesn't matter
            headers = {**self.headers, "Mcp-Session-Id": self.session}
            try:
                _OPENER.open(urllib.request.Request(self.url, headers=headers, method="DELETE"), timeout=1).close()
            except (OSError, ValueError, http.client.HTTPException, Stop):
                pass


class _LegacySse:
    """The older HTTP+SSE transport (`type: "sse"`): a GET stream names a URL to POST to, and answers come back
    on the stream. It has no stateless revision, so no server/discover."""
    can_discover, modern, version = False, False, ""

    def __init__(self, url: str, headers: Mapping[str, str], deadline: float):
        self.headers, self.deadline, self.rid = dict(headers), deadline, 0
        self.stream = _open(urllib.request.Request(url, headers={**self.headers, "Accept": "text/event-stream"}),
                            deadline)
        self.events = _sse_events(self.stream, deadline)
        self.post_url = next((urllib.parse.urljoin(url, data.strip()) for event, data in self.events
                              if event == "endpoint"), "")
        if not self.post_url:
            self.stream.close()
            raise Failed("the server's event stream named no endpoint")
        if _origin(self.post_url) != _origin(url):      # never send the configured headers to another host
            self.stream.close()
            raise Failed("the server named an endpoint on another host")

    def _post(self, msg: dict) -> None:
        headers = {**self.headers, "Content-Type": "application/json"}
        data = json.dumps(msg).encode("utf-8")
        _open(urllib.request.Request(self.post_url, data, headers, method="POST"), self.deadline).close()

    def notify(self, method: str, params: dict | None = None) -> None:
        self._post(_message(method, params))

    def request(self, method: str, params: dict) -> dict:
        self.rid += 1
        self._post(_message(method, params, self.rid))
        return _answer_in(self.events, self.rid)

    def close(self) -> None:
        self.stream.close()


def _origin(url: str) -> tuple[str, str]:
    parts = urllib.parse.urlsplit(url)
    return parts.scheme.lower(), parts.netloc.lower()
