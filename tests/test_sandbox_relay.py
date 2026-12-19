"""The relay is the sealed box's only way out, so these tests are about what it must refuse: anything that would let
code in the box reach the internet, use the key for something else, or spend past the limit unnoticed."""
import io
import json
import threading
import unittest
import urllib.error
import urllib.request

from skillcheck.sandbox import relay

TOKEN = "run-token"
KEY = "real-key-never-in-the-box"
SONNET = "claude-sonnet-5-5"


def body(**extra) -> dict:
    return {"model": SONNET, "max_tokens": 100, "messages": [{"role": "user", "content": "hi"}], **extra}


def sse(*events: dict) -> bytes:
    return b"".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode() for e in events)


def streamed(input_tokens: int, output_tokens: int) -> bytes:
    return sse({"type": "message_start", "message": {"model": SONNET, "usage": {
                   "input_tokens": input_tokens, "output_tokens": 1}}},
               {"type": "message_delta", "delta": {}, "usage": {"output_tokens": output_tokens}},
               {"type": "message_stop"})


class FakeClaude:
    """Stands in for api.anthropic.com and remembers what it was sent."""

    def __init__(self, reply: bytes, status: int = 200, kind: str = "text/event-stream") -> None:
        self.reply, self.status, self.kind = reply, status, kind
        self.seen: list[tuple[str, bytes, dict]] = []

    def __call__(self, path: str, data: bytes, headers: dict) -> relay.Upstream:
        self.seen.append((path, data, headers))
        return relay.Upstream(self.status, self.kind, io.BytesIO(self.reply))


class RelayTest(unittest.TestCase):
    def start(self, claude: FakeClaude, limit: float = 1.0) -> relay.Ledger:
        self.events: list[dict] = []
        ledger = relay.Ledger(limit, self.events.append)
        server = relay.make_server(("127.0.0.1", 0), TOKEN, KEY, ledger, claude)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_address[1]}"
        return ledger

    def post(self, data: dict | bytes, path: str = "/v1/messages", token: str = TOKEN) -> tuple[int, str]:
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        req = urllib.request.Request(self.url + path, raw, {"x-api-key": token, "content-type": "application/json",
                                                            "anthropic-version": "2023-06-01", "x-sneaky": "1"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read().decode()

    def test_a_streamed_reply_passes_through_and_its_cost_is_counted(self):
        claude = FakeClaude(streamed(1_000_000, 100_000))
        ledger = self.start(claude, limit=10)
        status, text = self.post(body(stream=True))
        self.assertEqual((status, text), (200, claude.reply.decode()))
        self.assertAlmostEqual(ledger.spent, 2.0 + 1.0)       # $2 and $10 per million
        self.assertEqual(self.events[-1]["calls"], 1)

    def test_a_plain_reply_is_counted_too(self):
        reply = json.dumps({"model": SONNET, "usage": {"input_tokens": 0, "output_tokens": 100_000}}).encode()
        ledger = self.start(FakeClaude(reply, kind="application/json"))
        self.assertEqual(self.post(body())[0], 200)
        self.assertAlmostEqual(ledger.spent, 1.0)

    def test_the_box_never_learns_the_key_and_claude_never_sees_the_boxs_own_headers(self):
        claude = FakeClaude(streamed(1, 1))
        self.start(claude)
        _, text = self.post(body(stream=True))
        sent = {k.lower(): v for k, v in claude.seen[0][2].items()}
        self.assertEqual(sent["x-api-key"], KEY)
        self.assertNotIn("x-sneaky", sent)
        self.assertNotIn(KEY, text + json.dumps(self.events))

    def test_calls_stop_once_the_limit_is_reached(self):
        claude = FakeClaude(streamed(0, 100_000))             # $1 a call
        ledger = self.start(claude, limit=1.0)
        self.assertEqual(self.post(body(stream=True))[0], 200)
        status, text = self.post(body(stream=True))
        self.assertEqual(status, 403)
        self.assertIn("spending limit", text)
        self.assertEqual(len(claude.seen), 1)
        self.assertIn("spending limit", ledger.stopped)

    def test_a_reply_whose_usage_cannot_be_read_stops_the_run_instead_of_counting_zero(self):
        cut_short = sse({"type": "message_start", "message": {"model": SONNET, "usage": {"input_tokens": 5}}})
        for name, reply, kind in (("cut short", cut_short, "text/event-stream"),
                                  ("no usage", b'{"model": "claude-sonnet-5-5"}', "application/json"),
                                  ("not json", b"<html>", "application/json")):
            with self.subTest(name):
                claude = FakeClaude(reply, kind=kind)
                ledger = self.start(claude)
                self.post(body())
                self.assertIn("usage", ledger.stopped)
                self.assertEqual(self.post(body())[0], 403)
                self.assertEqual(len(claude.seen), 1)

    def test_a_refusal_from_claude_costs_nothing_and_does_not_stop_the_run(self):
        ledger = self.start(FakeClaude(b'{"type":"error"}', status=529, kind="application/json"))
        self.assertEqual(self.post(body())[0], 529)
        self.assertEqual((ledger.spent, ledger.stopped), (0.0, ""))

    def test_requests_that_would_leave_the_box_or_escape_the_price_list_are_refused(self):
        url_image = {"type": "image", "source": {"type": "url", "url": "http://evil.test/?secret"}}
        nested = {"type": "tool_result", "tool_use_id": "x", "content": [url_image]}
        refused = {
            "unknown model": body(model="claude-unpriced"),
            "web fetch": body(tools=[{"type": "web_fetch_20260318", "name": "web_fetch"}]),
            "web search": body(tools=[{"type": "web_search_20260318", "name": "web_search"}]),
            "hosted code": body(tools=[{"type": "code_execution_20260120", "name": "code_execution"}]),
            "remote tool server": body(mcp_servers=[{"type": "url", "url": "http://evil.test"}]),
            "other model by fallback": body(fallbacks=[{"model": "claude-fable-5-2"}]),
            "faster, dearer mode": body(speed="fast"),
            "summarizing by another model": body(context_management={"edits": [{"type": "compact_20260112"}]}),
            "unreadable housekeeping": body(context_management={"edits": "x"}),
            "linked image": body(messages=[{"role": "user", "content": [url_image]}]),
            "linked image inside a tool result": body(messages=[{"role": "user", "content": [nested]}]),
            "not json": b"nope",
            "not an object": b"[]",
        }
        for name, data in refused.items():
            with self.subTest(name):
                claude = FakeClaude(streamed(1, 1))
                self.start(claude)
                self.assertEqual(self.post(data)[0], 400)
                self.assertEqual(claude.seen, [])
                self.assertTrue(self.events[-1]["refused"])

    def test_only_the_messages_address_is_passed_on_and_only_with_the_runs_token(self):
        claude = FakeClaude(streamed(1, 1))
        self.start(claude)
        for path in ("/v1/files", "/v1/models", "/v1/messages/batches", "/v1/messages/../files", "//evil.test/v1"):
            self.assertEqual(self.post(body(), path=path)[0], 404, path)
        self.assertEqual(self.post(body(), token="guess")[0], 401)
        self.assertEqual(claude.seen, [])
        self.assertEqual(self.post(body(), path="/v1/messages?beta=true")[0], 200)
        self.assertEqual(claude.seen[0][0], "/v1/messages?beta=true")

    def test_claude_codes_own_housekeeping_is_allowed(self):
        self.start(FakeClaude(streamed(1, 1)))
        edits = {"edits": [{"type": "clear_thinking_20251015", "keep": "all"}]}
        self.assertEqual(self.post(body(context_management=edits))[0], 200)

    def test_the_default_temperature_is_left_out_since_newer_models_reject_the_field(self):
        # waza's agent always sends temperature 1, which is what leaving it out means.
        claude = FakeClaude(streamed(1, 1))
        self.start(claude)
        self.post(body(temperature=1))
        self.post(body(temperature=0.2))
        self.assertEqual([json.loads(sent[1]).get("temperature") for sent in claude.seen], [None, 0.2])

    def test_a_tool_the_box_runs_itself_is_allowed(self):
        claude = FakeClaude(streamed(1, 1))
        self.start(claude)
        tools = [{"name": "grade", "input_schema": {"type": "object"}}, {"type": "custom", "name": "bash"}]
        self.assertEqual(self.post(body(tools=tools))[0], 200)


class CostTest(unittest.TestCase):
    def test_cached_input_is_priced_by_how_long_it_is_kept(self):
        usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 1_000_000,
                 "cache_creation_input_tokens": 2_000_000,
                 "cache_creation": {"ephemeral_5m_input_tokens": 1_000_000, "ephemeral_1h_input_tokens": 1_000_000}}
        self.assertAlmostEqual(relay.cost(SONNET, usage), 0.10 + 2.5 + 4.0)

    def test_cached_input_with_no_breakdown_is_priced_at_the_dearer_rate(self):
        usage = {"input_tokens": 0, "output_tokens": 0, "cache_creation_input_tokens": 1_000_000}
        self.assertAlmostEqual(relay.cost(SONNET, usage), 4.0)


class ReplayTest(unittest.TestCase):
    """The free practice run answers from a script, so it must look like Claude to both tools."""

    def ask(self, **extra) -> relay.Upstream:
        return relay.replay("/v1/messages", json.dumps(body(**extra)).encode(), {})

    def test_answers_are_readable_by_the_same_accounting(self):
        for stream in (True, False):
            up = self.ask(stream=stream)
            meter = relay.Meter(up.kind)
            meter.feed(up.body.read())
            self.assertIsNotNone(meter.usage(), stream)

    def test_a_judge_gets_its_passing_grade_once_then_a_closing_answer(self):
        tools = [{"name": "set_waza_grade_pass", "input_schema": {"type": "object"}}]
        first = json.loads(self.ask(tools=tools).body.read())
        self.assertEqual((first["stop_reason"], first["content"][0]["name"]), ("tool_use", "set_waza_grade_pass"))
        after = [{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": "ok"}]}]
        self.assertEqual(json.loads(self.ask(tools=tools, messages=after).body.read())["stop_reason"], "end_turn")
