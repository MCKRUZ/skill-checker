"""The MCP probe against fake servers: a stdio server written to a temp folder and an HTTP server on 127.0.0.1.
No real server from anyone's config is started and nothing leaves this machine."""
from __future__ import annotations

import email.message
import http.client
import io
import json
import os
import queue
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import urllib.response
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING
from unittest import mock

from skillcheck import mcp_probe, mcp_transport
from skillcheck.mcp_probe import ProbeResult, ToolInfo, estimate_tokens, probe, tokens_loaded

TOOLS = [
    [{"name": "echo", "description": "Echo text back", "inputSchema": {"type": "object", "properties": {"text": {}}}}],
    [{"name": "shout", "description": "Echo text in capitals", "inputSchema": {"type": "object"},
      "_meta": {"anthropic/alwaysLoad": True}}],
]
INIT = {"protocolVersion": "2025-11-25", "serverInfo": {"name": "fake", "version": "1.2"},
        "instructions": "Use echo to echo.", "capabilities": {"tools": {}}}
DISCOVER = {"supportedVersions": ["2026-07-28"], "instructions": "Modern echo.", "capabilities": {},
            "_meta": {"io.modelcontextprotocol/serverInfo": {"name": "fake-modern", "version": "2.0"}}}
NO_METHOD = {"code": -32601, "message": "Method not found"}


def answer(msg: dict, modern: bool = False) -> dict | None:
    """What the fake server says to one message: legacy servers speak `initialize`, modern ones `server/discover`."""
    method, rid = msg.get("method"), msg.get("id")
    if rid is None:
        return None
    meta_ok = (msg.get("params") or {}).get("_meta", {}).get("io.modelcontextprotocol/protocolVersion") == "2026-07-28"
    if method == "initialize" and not modern:
        return {"jsonrpc": "2.0", "id": rid, "result": INIT}
    if method == "server/discover" and modern and meta_ok:
        return {"jsonrpc": "2.0", "id": rid, "result": DISCOVER}
    if method == "tools/list" and meta_ok == modern:
        page = 1 if (msg.get("params") or {}).get("cursor") == "page2" else 0
        result = {"tools": TOOLS[page], **({"nextCursor": "page2"} if page == 0 else {})}
        return {"jsonrpc": "2.0", "id": rid, "result": result}
    return {"jsonrpc": "2.0", "id": rid, "error": NO_METHOD}


FAKE_SERVER = r'''
import json, os, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
mode = sys.argv[1]
if mode == "exit":
    sys.stderr.write("cannot start: token " + os.environ.get("FAKE_TOKEN", "<missing>") + " rejected\n")
    sys.exit(3)
if mode == "orphan":                         # exits at once, leaving a child that holds its pipes open
    subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    sys.exit(0)
if mode == "hang":
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    with open(sys.argv[2], "w") as f:
        f.write(f"{os.getpid()} {child.pid}")
    time.sleep(60)
from fake_answers import answer
print("a banner line that is not JSON", flush=True)
for line in sys.stdin:
    msg = json.loads(line)
    print(json.dumps({"jsonrpc": "2.0", "method": "notifications/message", "params": {"data": "log"}}), flush=True)
    reply = answer(msg, modern=mode == "modern")
    if reply:
        print(json.dumps(reply), flush=True)
'''


def alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes
        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x1000, False, pid)     # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        kernel.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel.CloseHandle(handle)
        return code.value == 259                             # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


class StdioProbeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "fake_server.py").write_text(FAKE_SERVER, encoding="utf-8")
        source = Path(__file__).read_text(encoding="utf-8")
        start, end = source.index("TOOLS = ["), source.index("FAKE_SERVER = ")
        (self.tmp / "fake_answers.py").write_text("from __future__ import annotations\n" + source[start:end],
                                                  encoding="utf-8")

    def config(self, *args: str, **extra) -> dict:
        return {"command": sys.executable, "args": [str(self.tmp / "fake_server.py"), *args], **extra}

    def test_legacy_server_lists_every_page_of_tools(self):
        result = probe(self.config("legacy"), timeout=10)
        self.assertEqual(result.status, "ok", result.error)
        self.assertEqual((result.server_name, result.server_version), ("fake", "1.2"))
        self.assertEqual(result.protocol_version, "2025-11-25")
        self.assertEqual(result.instructions, "Use echo to echo.")
        self.assertEqual([t.name for t in result.tools], ["echo", "shout"])
        self.assertEqual(result.tools[0].input_schema["type"], "object")
        self.assertEqual([t.always_load for t in result.tools], [False, True])
        self.assertGreater(result.all_tools, result.at_start)
        self.assertGreaterEqual(result.latency_ms, 0)

    def test_modern_server_is_reached_through_server_discover(self):
        result = probe(self.config("modern"), timeout=10, cwd=str(self.tmp))
        self.assertEqual(result.status, "ok", result.error)
        self.assertEqual((result.server_name, result.server_version), ("fake-modern", "2.0"))
        self.assertEqual(result.protocol_version, "2026-07-28")
        self.assertEqual(result.instructions, "Modern echo.")
        self.assertEqual(len(result.tools), 2)

    def test_server_that_exits_fails_with_its_stderr_and_no_env_value(self):
        with mock.patch.dict(os.environ, {"SKILLCHECK_PROBE_TEST_TOKEN": "tok-SECRET-4242"}):
            result = probe(self.config("exit", env={"FAKE_TOKEN": "${SKILLCHECK_PROBE_TEST_TOKEN}"}), timeout=10)
        self.assertEqual(result.status, "failed")
        self.assertIn("rejected", result.error)
        self.assertIn("***", result.error)            # the secret reached the server and was hidden on the way back
        self.assertNotIn("tok-SECRET-4242", repr(result))
        self.assertNotIn("SECRET", repr(result))

    def test_server_that_never_answers_times_out_and_its_whole_tree_is_gone(self):
        pids_file = self.tmp / "pids.txt"
        started = time.monotonic()
        result = probe(self.config("hang", str(pids_file)), timeout=2)
        self.assertLess(time.monotonic() - started, 8)
        self.assertEqual(result.status, "timed_out")
        pids = [int(p) for p in pids_file.read_text().split()]
        self.assertEqual(len(pids), 2)
        self.assertEqual([p for p in pids if alive(p)], [])

    def test_server_that_exits_but_leaves_a_child_holding_its_pipes_ends_in_time(self):
        started = time.monotonic()
        result = probe(self.config("orphan"), timeout=3)
        self.assertLess(time.monotonic() - started, 6)
        self.assertIn(result.status, ("failed", "timed_out"))

    def test_missing_command_fails(self):
        result = probe({"command": str(self.tmp / "no-such-server.exe")}, timeout=5)
        self.assertEqual(result.status, "failed")
        self.assertTrue(result.error)


class FakeHttp:
    """The fake HTTP MCP server's behaviour, apart from how bytes reach it: `handle` returns (status, headers,
    body), where a body is bytes or, for an event stream that stays open, an iterator of byte chunks."""

    def __init__(self):
        self.seen: list[tuple[str, str, dict]] = []
        self.outbox: queue.Queue = queue.Queue()

    def handle(self, verb: str, path: str, headers: dict, body: bytes) -> tuple[int, dict, object]:
        headers = {k.lower(): v for k, v in headers.items()}
        if verb == "GET":
            return 200, {"Content-Type": "text/event-stream"}, self._events()
        if verb == "DELETE":
            return 200, {}, b""
        msg = json.loads(body or b"{}")
        self.seen.append((path, msg.get("method"), headers))
        if path == "/moved":                         # sends the request on to another host
            return 302, {"Location": "http://elsewhere.invalid/mcp"}, b""
        if path == "/locked":
            return 401, {"WWW-Authenticate": 'Bearer resource_metadata="http://127.0.0.1/x"'}, b""
        if path == "/echo-headers":
            return 500, {"Content-Type": "text/plain"}, f"bad key {headers.get('x-key')}".encode()
        if path.startswith("/messages"):
            reply = answer(msg)
            if reply:
                self.outbox.put(reply)
            return 202, {}, b""
        if path == "/modern":
            if headers.get("mcp-protocol-version") != "2026-07-28" or headers.get("mcp-method") != msg["method"]:
                return 400, {}, json.dumps({"jsonrpc": "2.0", "id": msg.get("id"), "error": NO_METHOD}).encode()
            return 200, {"Content-Type": "application/json"}, json.dumps(answer(msg, modern=True)).encode()
        return self._streamable(msg, headers)

    def _streamable(self, msg: dict, headers: dict) -> tuple[int, dict, object]:
        reply = answer(msg)
        if reply is None:
            return 202, {}, b""
        if msg["method"] == "initialize":
            return 200, {"Content-Type": "application/json", "Mcp-Session-Id": "sess-1"}, json.dumps(reply).encode()
        if headers.get("mcp-session-id") != "sess-1" or headers.get("mcp-protocol-version") != "2025-11-25":
            return 400, {"Content-Type": "text/plain"}, b"missing session or version header"
        if msg.get("params", {}).get("cursor"):
            return 200, {"Content-Type": "application/json"}, json.dumps(reply).encode()
        log = {"jsonrpc": "2.0", "method": "notifications/message", "params": {}}
        stream = f"event: message\ndata: {json.dumps(log)}\n\nevent: message\ndata: {json.dumps(reply)}\n\n"
        return 200, {"Content-Type": "text/event-stream"}, stream.encode()

    def _events(self):
        yield b"event: endpoint\ndata: /messages?session=1\n\n"
        while True:
            try:
                reply = self.outbox.get(timeout=5)
            except queue.Empty:
                return
            yield f"event: message\ndata: {json.dumps(reply)}\n\n".encode()


class _ChunkReader(io.RawIOBase):
    """A response body read from an iterator of chunks, so an open event stream can be read line by line."""

    def __init__(self, chunks):
        self.chunks, self.buffer = iter(chunks), b""

    def readable(self) -> bool:
        return True

    def readinto(self, target) -> int:
        if not self.buffer:
            self.buffer = next(self.chunks, b"")
        n = min(len(target), len(self.buffer))
        target[:n], self.buffer = self.buffer[:n], self.buffer[n:]
        return n


class _InMemory(urllib.request.BaseHandler):
    """Hands every http request urllib makes to a FakeHttp in this process: no socket at all."""
    handler_order = 100

    def __init__(self, fake: FakeHttp):
        self.fake = fake

    def http_open(self, req: urllib.request.Request):
        parts = urllib.parse.urlsplit(req.full_url)
        path = parts.path + (f"?{parts.query}" if parts.query else "")
        code, headers, body = self.fake.handle(req.get_method(), path, dict(req.header_items()), req.data or b"")
        msg = email.message.Message()
        for key, value in headers.items():
            msg[key] = value
        if body == b"broken":
            fp = mock.Mock(closed=False, read=mock.Mock(side_effect=http.client.IncompleteRead(b"")))
        else:
            fp = io.BufferedReader(_ChunkReader([body] if isinstance(body, bytes) else body))
        if code >= 400:
            raise urllib.error.HTTPError(req.full_url, code, "error", msg, fp)
        resp = urllib.response.addinfourl(fp, msg, req.full_url, code)
        resp.msg = "OK"                              # urllib's error check reads it, as on a real response
        return resp


def _handler_for(fake: FakeHttp) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            pass

        def _serve(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            code, headers, payload = fake.handle(self.command, self.path, dict(self.headers.items()), body)
            self.send_response(code)
            for key, value in headers.items():
                self.send_header(key, value)
            if isinstance(payload, bytes):
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            self.send_header("Connection", "close")
            self.end_headers()
            for chunk in payload:
                self.wfile.write(chunk)
                self.wfile.flush()

        do_GET = do_POST = do_DELETE = _serve

    return Handler


def loopback_http_is_rewritten() -> bool:
    """True when something on this machine rewrites localhost HTTP replies, as Avast Web Shield does (it swaps
    Content-Length for a `transfer-encoding: chunked` it doesn't honour). Then no HTTP client can read them."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler_for(FakeHttp()))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with socket.create_connection(server.server_address, timeout=5) as conn:
            body = b'{"jsonrpc": "2.0", "id": 1, "method": "initialize"}'
            conn.sendall(b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n"
                         b"Content-Length: %d\r\n\r\n%s" % (len(body), body))
            reply = b""
            while chunk := conn.recv(4096):
                reply += chunk
        return b"content-length:" not in reply.lower()
    finally:
        server.shutdown()
        server.server_close()


class HttpScenarios(unittest.TestCase if TYPE_CHECKING else object):
    """Each HTTP case, run once per way of reaching the fake server (see the two TestCases below)."""
    fake: FakeHttp

    def url(self, path: str) -> str:
        raise NotImplementedError

    def test_a_redirect_is_never_followed_so_the_sign_in_header_goes_nowhere_else(self):
        config = {"type": "http", "url": self.url("/moved"), "headers": {"Authorization": "Bearer abc-123-xyz"}}
        result = probe(config, timeout=10)
        self.assertEqual(result.status, mcp_probe.FAILED)
        self.assertIn("elsewhere.invalid", result.error)
        self.assertIn("redirect", result.error)
        self.assertEqual([path for path, _, _ in self.fake.seen], ["/moved"], "nothing went to the other host")

    def test_streamable_http_ok_with_headers_session_and_both_answer_kinds(self):
        config = {"type": "http", "url": self.url("/mcp"), "headers": {"Authorization": "Bearer abc-123-xyz"}}
        result = probe(config, timeout=10)
        self.assertEqual(result.status, "ok", result.error)
        self.assertEqual([t.name for t in result.tools], ["echo", "shout"])
        self.assertEqual(result.instructions, "Use echo to echo.")
        methods = [m for _, m, _ in self.fake.seen]
        self.assertEqual(methods, ["initialize", "notifications/initialized", "tools/list", "tools/list"])
        for _, _, headers in self.fake.seen:
            self.assertEqual(headers["authorization"], "Bearer abc-123-xyz")
            self.assertIn("text/event-stream", headers["accept"])
            self.assertIn("application/json", headers["accept"])

    def test_401_means_needs_sign_in(self):
        result = probe({"type": "http", "url": self.url("/locked")}, timeout=10)
        self.assertEqual(result.status, "needs_sign_in")
        self.assertEqual(result.tools, ())

    def test_modern_http_server(self):
        result = probe({"type": "http", "url": self.url("/modern")}, timeout=10)
        self.assertEqual(result.status, "ok", result.error)
        self.assertEqual(result.protocol_version, "2026-07-28")
        self.assertEqual(len(result.tools), 2)

    def test_legacy_sse_transport(self):
        result = probe({"type": "sse", "url": self.url("/sse")}, timeout=10)
        self.assertEqual(result.status, "ok", result.error)
        self.assertEqual([t.name for t in result.tools], ["echo", "shout"])

    def test_header_value_never_appears_in_an_error(self):
        config = {"type": "http", "url": self.url("/echo-headers"), "headers": {"X-Key": "hdr-SECRET-77"}}
        result = probe(config, timeout=5)
        self.assertEqual(result.status, "failed")
        self.assertIn("***", result.error)            # the server echoed the header back and it was hidden
        self.assertNotIn("hdr-SECRET-77", repr(result))


class InMemoryHttpTest(HttpScenarios, unittest.TestCase):
    def setUp(self):
        self.fake = FakeHttp()
        opener = urllib.request.build_opener(_InMemory(self.fake), mcp_transport._NoRedirect)
        patcher = mock.patch.object(mcp_transport, "_OPENER", opener)
        patcher.start()
        self.addCleanup(patcher.stop)

    def url(self, path: str) -> str:
        return "http://mcp.invalid" + path

    def test_a_reply_that_breaks_http_is_a_failure_not_a_crash(self):
        with mock.patch.object(FakeHttp, "_streamable", return_value=(200, {}, b"broken")):
            result = probe({"type": "http", "url": self.url("/mcp")}, timeout=5)
        self.assertEqual(result.status, "failed")
        self.assertIn("IncompleteRead", result.error)

    def test_only_http_urls_are_called(self):
        result = probe({"type": "http", "url": "file:///C:/Windows/win.ini"}, timeout=3)
        self.assertEqual(result.status, "failed")
        self.assertIn("http", result.error)
        self.assertEqual(self.fake.seen, [])


@unittest.skipIf(loopback_http_is_rewritten(), "something on this machine (e.g. Avast Web Shield) rewrites "
                                              "localhost HTTP replies; InMemoryHttpTest covers the same cases")
class LoopbackHttpTest(HttpScenarios, unittest.TestCase):
    def setUp(self):
        self.fake = FakeHttp()
        server = ThreadingHTTPServer(("127.0.0.1", 0), _handler_for(self.fake))
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_address[1]}"

    def url(self, path: str) -> str:
        return self.base + path


class BadConfigTest(unittest.TestCase):
    """A config the probe can't use is a failed result, never an exception, and never shows its secrets."""

    def test_a_header_with_a_newline_fails_without_showing_it(self):
        # A ${VAR} filled from a token file often ends in a newline; http.client refuses it and quotes the value.
        with mock.patch.dict(os.environ, {"SKILLCHECK_PROBE_TEST_TOKEN": "Bearer tok-SECRET-9\n"}):
            config = {"type": "http", "url": "http://127.0.0.1:9/mcp",
                      "headers": {"Authorization": "${SKILLCHECK_PROBE_TEST_TOKEN}"}}
            result = probe(config, timeout=3)
        self.assertEqual(result.status, "failed")
        self.assertNotIn("SECRET", repr(result))

    def test_a_malformed_url_fails(self):
        result = probe({"type": "http", "url": "http://[::1/mcp"}, timeout=3)
        self.assertEqual(result.status, "failed")


def _result(**kw) -> ProbeResult:
    tools = (ToolInfo("a", "x" * 40, '{"type":"object"}', False), ToolInfo("b", "y" * 80, "{}", True))
    return mcp_probe.build_result("ok", 5, instructions="i" * 40, tools=tools, **kw)


class EstimateTest(unittest.TestCase):
    def test_estimate_is_characters_over_four_rounded_up(self):
        self.assertEqual([estimate_tokens(t) for t in ("", "abcd", "abcde")], [0, 1, 2])

    def test_at_start_is_names_and_instructions_and_all_tools_adds_the_rest(self):
        r = _result()
        self.assertEqual(r.at_start, estimate_tokens("i" * 40) + estimate_tokens("a") + estimate_tokens("b"))
        full = sum(estimate_tokens(t.name + t.description + t.schema_json) for t in r.tools)
        self.assertEqual(r.all_tools, estimate_tokens("i" * 40) + full)

    def test_which_estimate_applies(self):
        r = _result()
        b_extra = estimate_tokens("y" * 80 + "{}")
        self.assertEqual(tokens_loaded(r, None), r.at_start + b_extra)          # default: deferred
        self.assertEqual(tokens_loaded(r, "true"), r.at_start + b_extra)
        self.assertEqual(tokens_loaded(r, "false"), r.all_tools)
        self.assertEqual(tokens_loaded(r, "FALSE", server_always_load=False), r.all_tools)
        self.assertEqual(tokens_loaded(r, None, server_always_load=True), r.all_tools)
        self.assertEqual(tokens_loaded(r, None, server_always_load=False), r.at_start)

    def test_auto_loads_everything_only_under_the_threshold(self):
        r = _result()
        deferred = tokens_loaded(r, None)
        self.assertEqual(tokens_loaded(r, "auto", tool_tokens_all_servers=19_999, context_window=200_000), r.all_tools)
        self.assertEqual(tokens_loaded(r, "auto", tool_tokens_all_servers=20_000, context_window=200_000), deferred)
        self.assertEqual(tokens_loaded(r, "auto:5", tool_tokens_all_servers=9_999, context_window=200_000), r.all_tools)
        self.assertEqual(tokens_loaded(r, "auto:5", tool_tokens_all_servers=10_000, context_window=200_000), deferred)
        self.assertEqual(tokens_loaded(r, "auto"), r.all_tools)                # this server alone is tiny

    def test_result_is_immutable(self):
        r = _result()
        with self.assertRaises(AttributeError):
            r.status = "failed"


if __name__ == "__main__":
    unittest.main()
