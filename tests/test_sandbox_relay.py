"""The relay is the sealed box's only way out, so these tests are about what it must refuse: anything that would let
code in the box reach the internet, use the key for something else, or spend past the limit unnoticed."""
import io
import json
import socket
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

from skillcheck.sandbox import relay

TOKEN = "run-token"
KEY = "real-key-never-in-the-box"
SONNET = "claude-sonnet-5-5"
HAIKU = "claude-haiku-5-5"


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


class RelayBase(unittest.TestCase):
    """A relay on a free local port, with a stand-in for Claude, and a way to post to it. It holds no tests."""

    def start(self, claude: FakeClaude, limit: float = 1.0, watch: str = "",
              prompts: tuple[str, ...] = (), judge_model: str = "") -> relay.Ledger:
        self.events: list[dict] = []
        ledger = relay.Ledger(limit, self.events.append)
        server = relay.make_server(("127.0.0.1", 0), TOKEN, KEY, ledger, claude, watch, prompts, judge_model)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_address[1]}"
        return ledger

    def post(self, data: dict | bytes, path: str = "/v1/messages", token: str = TOKEN,
             beta: str = "") -> tuple[int, str]:
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        req = urllib.request.Request(self.url + path, raw, {"x-api-key": token, "content-type": "application/json",
                                                            "anthropic-version": "2023-06-01", "x-sneaky": "1",
                                                            "anthropic-beta": beta})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read().decode()


class RelayTest(RelayBase):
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

    def test_no_call_is_sent_that_could_pass_the_limit(self):
        # Code in the box can ask for anything, so the limit has to hold for the dearest request it could write.
        claude = FakeClaude(streamed(1, 1))
        ledger = self.start(claude, limit=2.0)
        big = body(model="claude-opus-5-5", max_tokens=128_000, messages=[{"role": "user", "content": "x" * 900_000}])
        status, text = self.post(big)
        self.assertEqual((status, claude.seen), (403, []))
        self.assertIn("spending limit", text)
        self.assertIn("spending limit", ledger.stopped)

    def test_an_answer_is_kept_short_enough_for_what_is_left(self):
        claude = FakeClaude(streamed(1, 1))
        ledger = self.start(claude, limit=0.5)
        self.assertEqual(self.post(body(max_tokens=128_000))[0], 200)
        sent = json.loads(claude.seen[0][1])["max_tokens"]
        self.assertLess(sent * 10 / 1_000_000, 0.5)          # $10 per million tokens of answer
        self.assertGreater(sent, 40_000)
        self.assertFalse(ledger.stopped)                     # the answer was short anyway, so nothing was lost

    def test_an_answer_cut_short_by_the_limit_ends_the_run_so_it_is_never_graded(self):
        ledger = self.start(lambda _p, data, _h: relay.Upstream(200, "text/event-stream", io.BytesIO(
            streamed(1, json.loads(data)["max_tokens"]))), limit=0.5)
        self.post(body(max_tokens=128_000))
        self.assertIn("spending limit", ledger.stopped)
        self.assertLess(ledger.spent, 0.5)

    def test_pictures_and_pdfs_are_refused_because_their_cost_cannot_be_known_first(self):
        claude = FakeClaude(streamed(1, 1))
        self.start(claude)
        for kind, media in (("image", "image/png"), ("document", "application/pdf")):
            block = {"type": kind, "source": {"type": "base64", "media_type": media, "data": "AAAA"}}
            self.assertEqual(self.post(body(messages=[{"role": "user", "content": [block]}]))[0], 400)
        text = {"type": "document", "source": {"type": "text", "media_type": "text/plain", "data": "hi"}}
        self.assertEqual(self.post(body(messages=[{"role": "user", "content": [text]}]))[0], 200)
        self.assertEqual(len(claude.seen), 1)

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
            "one name given twice, read differently by each side":
                b'{"model": "claude-fable-5-2", "max_tokens": 9, "messages": [], "model": "claude-sonnet-5-5"}',
            "not a real number": b'{"model": "claude-sonnet-5-5", "max_tokens": NaN, "messages": []}',
            "no answer length": {"model": SONNET, "messages": []},
            "odd shapes": body(tools=7),
            "model that isn't a name": body(model=["claude-sonnet-5-5"]),
            "nested without end": b'{"model": "claude-sonnet-5-5", "max_tokens": 9, "messages": ' + b"[" * 100_000,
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

    def test_claude_gets_exactly_the_request_that_was_checked(self):
        claude = FakeClaude(streamed(1, 1))
        self.start(claude)
        raw = b'{ "model":"claude-sonnet-5-5",\n "max_tokens": 9, "messages": [] }'
        self.post(raw)
        self.assertEqual(claude.seen[0][1], json.dumps(json.loads(raw)).encode())

    def test_only_known_beta_switches_are_passed_on(self):
        claude = FakeClaude(streamed(1, 1))
        self.start(claude)
        self.post(body(), beta="claude-code-20250219, mcp-client-2025-11-20,effort-2025-11-24")
        self.assertEqual(claude.seen[0][2]["anthropic-beta"], "claude-code-20250219,effort-2025-11-24")

    def test_a_call_that_is_cut_off_is_still_owned_up_to(self):
        # The worst case is reported before the call is sent, so ending the run in the middle can't hide its cost.
        during = []

        def claude(_path, _data, _headers):
            during.append(dict(self.events[-1]))
            return relay.Upstream(200, "text/event-stream", io.BytesIO(streamed(10, 10)))

        self.start(claude)
        self.post(body(max_tokens=50_000))
        self.assertGreater(during[0]["unsettled_usd"], 0.5)       # 50,000 tokens at $10 per million, and the request
        self.assertEqual(self.events[-1]["unsettled_usd"], 0)

    def test_a_cost_that_is_never_learned_stays_on_the_bill_as_unsettled(self):
        self.start(FakeClaude(b"<html>", kind="application/json"))
        self.post(body(max_tokens=50_000))
        self.assertGreater(self.events[-1]["unsettled_usd"], 0.5)

    def test_a_call_that_never_left_is_free_but_one_that_may_have_arrived_is_not(self):
        for error, stopped in ((relay.NotSent("no network"), False), (ConnectionResetError("cut off"), True)):
            with self.subTest(error):
                ledger = self.start(mock.Mock(side_effect=error))
                self.assertEqual(self.post(body())[0], 502)
                self.assertEqual((bool(ledger.stopped), bool(ledger.unsettled)), (stopped, stopped))

    def test_a_flood_of_refused_requests_stops_the_run_and_the_reports(self):
        ledger = self.start(FakeClaude(streamed(1, 1)))
        for _ in range(relay.MAX_REFUSALS + 5):
            self.post(b"nope")
        self.assertIn("refused", ledger.stopped)
        self.assertIn("can be checked", ledger.stopped)      # and why, or nobody could do anything about it
        self.assertLessEqual(len(self.events), relay.MAX_REFUSALS + 1)

    def test_a_nonsense_length_is_refused_without_reading_on(self):
        self.start(FakeClaude(streamed(1, 1)))
        for length in ("-1", "lots"):
            with socket.create_connection(("127.0.0.1", int(self.url.rsplit(":", 1)[1])), 5) as s:
                s.sendall(f"POST /v1/messages HTTP/1.1\r\nx-api-key: {TOKEN}\r\ncontent-length: {length}\r\n\r\n"
                          .encode())
                self.assertIn(b" 400 ", s.recv(200))

    def test_each_task_is_seen_with_and_without_the_skill_so_a_count_cannot_stand_in_for_it(self):
        skill = {"type": "text", "text": "Hi\nBase directory for this skill: /tmp/work/skills/x\n"}
        self.start(FakeClaude(streamed(10, 5)), watch="Base directory for this skill: /tmp/work/skills/x",
                   prompts=('Say "one"', "Say two"))

        def ask(prompt: str, **extra) -> None:
            self.post(body(messages=[{"role": "user", "content": prompt}], **extra))

        for _ in range(5):
            ask('Say "one"', system=[skill])                  # one busy task, not five tasks
        ask("Say two")
        self.assertEqual((self.events[-1]["with"], self.events[-1]["without"]), ([0], [1]))
        ask("Say two", system=[skill])
        self.assertEqual((self.events[-1]["with"], self.events[-1]["without"]), ([0, 1], [1]))

    def test_each_half_is_charged_for_its_own_calls_and_the_judge_for_neither(self):
        skill = {"type": "text", "text": "Base directory for this skill: x"}
        self.start(FakeClaude(streamed(10, 5)), watch="Base directory for this skill: x", prompts=("Say one",))
        for extra in ({"system": [skill]}, {"system": [skill]}, {}):
            self.post(body(messages=[{"role": "user", "content": "Say one"}], **extra))
        self.post(body(messages=[{"role": "user", "content": "## Task\nSay one\n## Candidate output\none"}],
                       tools=[{"name": "set_waza_grade_pass", "input_schema": {"type": "object"}}]))
        last = self.events[-1]
        one = last["spent_without"]
        self.assertGreater(one, 0)
        self.assertAlmostEqual(last["spent_with"], 2 * one)
        self.assertAlmostEqual(last["spent_usd"], 4 * one)

    def test_a_judge_known_by_its_model_counts_for_neither_half(self):
        # claude plugin eval's judge reads the task and the answer, never the skill, and runs on its own model.
        self.start(FakeClaude(streamed(10, 5)), watch="my-skill:my-skill", prompts=("Say one",),
                   judge_model=HAIKU)
        self.post(body(model=HAIKU, messages=[{"role": "user", "content": "Criteria: x\nTask: Say one"}]))
        last = self.events[-1]
        self.assertEqual((last["with"], last["without"], last["spent_without"]), ([], [], 0.0))
        self.assertGreater(last["spent_usd"], 0)

    def test_the_judge_reading_a_task_does_not_pass_for_the_ai_doing_it_without_the_skill(self):
        # waza's judge is shown the task and the answer, never the skill, whichever half the answer came from.
        self.start(FakeClaude(streamed(10, 5)), watch="Base directory for this skill: x", prompts=("Say one",))
        self.post(body(messages=[{"role": "user", "content": "## Task\nSay one\n## Candidate output\none"}],
                       tools=[{"name": "set_waza_grade_pass", "input_schema": {"type": "object"}}]))
        self.assertEqual((self.events[-1]["with"], self.events[-1]["without"]), ([], []))

    def test_nothing_is_noted_when_nothing_is_watched_for(self):
        self.start(FakeClaude(streamed(10, 5)))
        self.post(body())
        self.assertEqual((self.events[-1]["with"], self.events[-1]["without"]), ([], []))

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


class HaikuPriceTest(unittest.TestCase):
    """Haiku 5.5 costs five times as much for a prompt over 100,000 tokens (pricing page, 2026-12-20)."""

    def test_a_short_prompt_is_priced_at_the_low_rate_and_a_long_one_at_the_high_rate(self):
        short = {"input_tokens": 1000, "output_tokens": 1000, "cache_read_input_tokens": 1000}
        self.assertAlmostEqual(relay.cost(HAIKU, short), (100 + 500 + 10) / 1_000_000)
        long = {"input_tokens": 1000, "output_tokens": 1000, "cache_read_input_tokens": 100_000}
        self.assertAlmostEqual(relay.cost(HAIKU, long), (500 + 2500 + 5000) / 1_000_000)

    def test_the_worst_case_always_assumes_the_high_rate(self):
        # A small request, yet priced as if long: the relay can't know the prompt's size in tokens before it is sent.
        self.assertAlmostEqual(relay.worst_cost(HAIKU, b"", 1_000_000),
                               (1_000_000 * 2.50 + relay.HIDDEN_INPUT * 0.625) / 1_000_000)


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

    def say(self, prompt: str) -> str:
        return json.loads(self.ask(messages=[{"role": "user", "content": prompt}]).body.read())["content"][0]["text"]

    def test_a_plugin_eval_judge_gets_the_one_word_it_asks_for(self):
        # The judge's request as claude plugin eval 2.1.329 sent it, seen through the practice relay on 2026-12-20.
        asked = ("You are grading the output of a coding agent against a criterion.\n\nCriterion:\nx\n\n\n"
                 "Agent output (last_message):\nPRACTICE ANSWER\n\n\nRespond with exactly one word: PASS or FAIL.")
        self.assertEqual("PASS", self.say(asked))

    def test_skillopt_can_practise_a_whole_lesson(self):
        """A weak answer, a poor grade, a proposed rule, a better answer and a good grade, all from the script."""
        weak = self.say("Complete the following task. # Skill\nBe brief.")
        poor = json.loads(self.say(f"Score how well the response satisfies the rubric, 0..1.\n# Response\n{weak}"))
        edits = json.loads(self.say("You are SkillOpt's optimizer. The agent keeps failing."))
        better = self.say(f"Complete the following task. # Skill\nBe brief.\n{edits[0]['content']}")
        good = json.loads(self.say(f"Score how well the response satisfies the rubric, 0..1.\n# Response\n{better}"))
        self.assertEqual(edits[0]["op"], "add")
        self.assertLess(poor["score"], 0.5)
        self.assertEqual(good["score"], 1)
