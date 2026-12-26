"""The sealed box's only way out: passes Claude requests on, adds the key, and stops at a spending limit.

It runs in a container of its own (see box.py) and uses the standard library only. Code inside the box is untrusted
and can send the relay anything, so a request is passed on only if every part of it is on a list here. That matters
beyond cost: Claude's own web tools, remote tool servers and linked images would each let the box reach the internet
through Anthropic.

Started with one line of JSON on stdin: {"token", "key", "limit_usd", "replay", "watch", "prompts"}. Prints one JSON line
per event, and exits when stdin closes, so it can't outlive skillcheck."""
from __future__ import annotations

import http.client
import io
import json
import os
import sys
import threading
from collections.abc import Callable, Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import IO, NamedTuple

PORT = 8080
HOST = "api.anthropic.com"
MAX_BODY = 32 * 1024 * 1024
MAX_REFUSALS = 50
LAST_CALL_WAIT = 30           # seconds a call still running gets to finish, and be counted, when the run ends
MAX_LIFE = 3 * 60 * 60        # seconds; longer than any run is allowed, SkillOpt's rounds included
HIDDEN_INPUT = 2000           # tokens Claude's side may add to a request, such as its own words about tools
JUDGES_TOOL = "set_waza_grade_pass"
SHORTEST_ANSWER = 1000        # tokens; with money for less than this, the run ends instead
PATHS = ("/v1/messages", "/v1/messages?beta=true")
SPENT_PATH = "/skillcheck/spent"   # what the run has spent and its limit, so the box can keep money for SkillOpt's exam
FORWARDED = ("anthropic-version", "content-type")
# The beta switches waza's agent and Claude Code send. Any other is left out, since it could turn on something new.
BETAS = ("claude-code-", "context-management-", "effort-", "interleaved-thinking-", "per-turn-control-",
         "thinking-binding-controls-", "thinking-token-count-")

# Dollars per million tokens: input, output, cache read, 5-minute cache write, 1-hour cache write.
# Checked 2026-12-24 against platform.claude.com/docs/en/about-claude/pricing.md. A model not listed is refused.
# Every model Settings offers for writing test tasks or testing in the box must be here (tests/test_claude_models.py).
PRICES = {
    "claude-fable-5-2": (8.0, 40.0, 0.20, 10.0, 16.0),
    "claude-sonnet-5-5": (2.0, 10.0, 0.10, 2.5, 4.0),
    "claude-opus-5-5": (4.0, 20.0, 0.20, 5.0, 8.0),
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125, 0.20),
}
# A model that costs more above a prompt size, in tokens counting cache reads and writes: (size, prices).
LONG_PROMPT = {"claude-haiku-5-5": (100_000, (0.50, 2.50, 0.05, 0.625, 1.0))}

FIELDS = frozenset({"model", "max_tokens", "messages", "system", "tools", "tool_choice", "stream", "thinking",
                    "output_config", "metadata", "temperature", "top_p", "top_k", "stop_sequences", "cache_control",
                    "context_management"})


class Upstream(NamedTuple):
    status: int
    kind: str                 # content type
    body: IO[bytes]


Sender = Callable[[str, bytes, dict], Upstream]


def prices(model: str, prompt: int | None = None) -> tuple[float, float, float, float, float]:
    """Dollars per million tokens: fresh input, output, cache read, 5-minute and 1-hour cache write. A prompt of
    unknown size gets the dearer rate."""
    long = LONG_PROMPT.get(model)
    return long[1] if long and (prompt is None or prompt > long[0]) else PRICES[model]


def cost(model: str, usage: dict, worst: bool = False) -> float:
    written = usage.get("cache_creation_input_tokens") or 0
    read_in = usage.get("cache_read_input_tokens") or 0
    prompt = None if worst else usage["input_tokens"] + read_in + written
    fresh, output, read, write_5m, write_1h = prices(model, prompt)
    short = min(written, (usage.get("cache_creation") or {}).get("ephemeral_5m_input_tokens") or 0)
    return (usage["input_tokens"] * fresh + usage["output_tokens"] * output + read_in * read
            + short * write_5m + (written - short) * write_1h) / 1_000_000


def worst_cost(model: str, raw: bytes, max_tokens: int) -> float:
    """The most a call can cost: the longest answer it allows, and a token for every byte sent. Text is the only thing
    sent (pictures and PDFs are refused), and a token of it is never less than a byte."""
    size = len(raw) + HIDDEN_INPUT
    kept = {} if b'"1h' in raw else {"ephemeral_5m_input_tokens": size}
    return cost(model, {"input_tokens": 0, "output_tokens": max_tokens, "cache_creation_input_tokens": size,
                        "cache_creation": kept}, worst=True)


class Ledger:
    """What the run has spent, and why it was stopped if it was. One call runs at a time (`turn`), and none is sent
    that could pass the limit. Each call's worst case is reported before it is sent: if the run ends in the middle,
    the last report still owns up to it."""

    def __init__(self, limit: float, report: Callable[[dict], None]) -> None:
        self.limit, self._report = limit, report
        self.spent, self.unsettled, self.calls, self.stopped = 0.0, 0.0, 0, ""
        self.with_: set[int] = set()         # tasks the AI was given together with the text to look for (the skill)
        self.without: set[int] = set()       # and tasks it was given on their own
        self.halves = {"with": 0.0, "without": 0.0}     # what each half's calls cost; the judge's count for neither
        self.turn = threading.Lock()
        self._refusals = 0
        self._refusing = threading.Lock()

    def _tell(self) -> None:
        self._report({"calls": self.calls, "spent_usd": round(self.spent, 6),
                      "unsettled_usd": round(self.unsettled, 6), "stopped": self.stopped,
                      "with": sorted(self.with_), "without": sorted(self.without),
                      "spent_with": round(self.halves["with"], 6), "spent_without": round(self.halves["without"], 6)})

    def longest_answer(self, model: str, raw: bytes, asked: int) -> int:
        """How many tokens of answer the money left can pay for, up to what was asked. 0 ends the run: too little is
        left for an answer worth having."""
        left = self.limit - self.spent - worst_cost(model, raw, 0)
        most = min(asked, int(left * 1_000_000 / prices(model)[1]))
        if most >= min(asked, SHORTEST_ANSWER):
            return most
        self.stop_for_limit()
        return 0

    def stop_for_limit(self) -> None:
        self.stopped = f"the next step could have passed the ${self.limit:.2f} spending limit"
        self._tell()

    def open(self, model: str, raw: bytes, max_tokens: int) -> None:
        self.unsettled = worst_cost(model, raw, max_tokens)
        self._tell()

    def not_billed(self) -> None:
        self.unsettled = 0.0
        self._tell()

    def charge(self, model: str, usage: dict | None, half: str = "") -> None:
        self.calls += 1
        if usage is None:
            self.stopped = "a reply's usage couldn't be read, so its cost is unknown"
        else:
            spent = cost(model, usage)
            self.spent += spent              # before the worst case is let go, so a read never comes out low
            self.unsettled = 0.0
            if half:
                self.halves[half] += spent
            if self.spent >= self.limit:
                self.stopped = f"the ${self.limit:.2f} spending limit was reached"
        self._tell()

    def refuse(self, why: str) -> None:
        with self._refusing:
            self._refusals += 1
            if self._refusals < MAX_REFUSALS:
                self._report({"refused": why})
            elif self._refusals == MAX_REFUSALS:
                self.stopped = f"{MAX_REFUSALS} requests were refused, the last because {why}"
                self._tell()


class Meter:
    """Reads the token usage out of a reply as it passes by."""

    def __init__(self, kind: str) -> None:
        self._streamed = "event-stream" in kind
        self._buffer = b""
        self._usage: dict = {}
        self._finished = False

    def feed(self, chunk: bytes) -> None:
        self._buffer += chunk
        if self._streamed:
            *lines, self._buffer = self._buffer.split(b"\n")
            for line in lines:
                if line.startswith(b"data:"):
                    self._event(line[5:])

    def _event(self, raw: bytes) -> None:
        try:
            event = json.loads(raw)
        except ValueError:
            return
        if event.get("type") == "message_stop":
            self._finished = True
        part = (event.get("message") or {}).get("usage") or event.get("usage") or {}
        self._usage.update({k: v for k, v in part.items() if v is not None})

    def usage(self) -> dict | None:
        """The finished reply's usage, or None when it can't be trusted to be complete."""
        usage = self._usage
        if not self._streamed:
            try:
                usage = json.loads(self._buffer).get("usage") or {}
            except (ValueError, AttributeError):
                return None
        elif not self._finished:
            return None
        counts = [usage.get("input_tokens"), usage.get("output_tokens")]
        return usage if all(isinstance(n, int) for n in counts) else None


def _once_each(pairs: list[tuple[str, object]]) -> dict:
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("a name is given twice")       # two readers could each pick a different one
    return data


def _no_constants(name: str) -> None:
    raise ValueError(f"{name} isn't JSON")


def _has_media(node: object) -> bool:
    """Anything but text: a link would reach outside the box, and what a picture or PDF costs can't be told first."""
    if isinstance(node, dict):
        source = node.get("source")
        if isinstance(source, dict) and source.get("type") not in ("text", "content"):
            return True
        return any(_has_media(v) for v in node.values())
    return isinstance(node, list) and any(_has_media(v) for v in node)


def refusal(raw: bytes) -> tuple[str, dict]:
    """Why a request must not be passed on ("" when it may be), and the request."""
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_once_each, parse_constant=_no_constants)
        return _refusal(data)
    except (ValueError, TypeError, AttributeError, RecursionError):
        return "the request isn't in a form that can be checked", {}


def _refusal(data: dict) -> tuple[str, dict]:
    if unknown := sorted(set(data) - FIELDS):
        return f"not allowed in the sealed box: {', '.join(unknown)[:200]}", data
    if data.get("model") not in PRICES:
        return f"no price is known for model {str(data.get('model'))[:80]!r}", data
    if type(data.get("max_tokens")) is not int or data["max_tokens"] < 1:
        return "the request doesn't say how long the answer may be", data
    for tool in data.get("tools") or []:
        if not isinstance(tool, dict) or tool.get("type", "custom") != "custom":
            return "tools that Anthropic runs are not allowed in the sealed box", data
    housekeeping = data.get("context_management") or {"edits": []}
    edits = housekeeping.get("edits") if isinstance(housekeeping, dict) else None
    if not isinstance(edits, list) or not all(isinstance(e, dict) and str(e.get("type")).startswith("clear_")
                                              for e in edits):
        return "only clearing old content is allowed in the sealed box, not summarizing it", data
    if _has_media([data.get("messages"), data.get("system")]):
        return "pictures, PDFs and links are not allowed in the sealed box", data
    return "", data


class NotSent(OSError):
    """Claude couldn't be reached at all, so the call can't have cost anything."""


def send_to_claude(path: str, data: bytes, headers: dict) -> Upstream:
    link = http.client.HTTPSConnection(HOST, timeout=600)
    try:
        link.connect()
    except OSError as e:
        raise NotSent(type(e).__name__) from e
    link.request("POST", path, data, headers)
    reply = link.getresponse()
    return Upstream(reply.status, reply.getheader("content-type", ""), reply)


def _judging(data: dict, judge_model: str = "") -> bool:
    """A judge reads each task too, always without the skill, so it would pass for the AI doing it without. waza's is
    known by its grading tool; claude plugin eval's by the model it is told to use, which does no task itself."""
    return (bool(judge_model) and data.get("model") == judge_model) or any(
        tool.get("name") == JUDGES_TOOL for tool in data.get("tools") or [])


def _inside(text: str) -> str:
    """How a text looks inside a request."""
    return json.dumps(text.strip())[1:-1]


def make_server(address: tuple[str, int], token: str, key: str, ledger: Ledger, send: Sender,
                watch: str = "", prompts: Sequence[str] = (), judge_model: str = "") -> ThreadingHTTPServer:
    marker, asked = _inside(watch), [_inside(p) for p in prompts]

    class Handler(BaseHTTPRequestHandler):
        timeout = 120                        # a box that stops reading or sending can't hold a call open

        def log_message(self, format: str, *args: object) -> None:
            pass

        def _fail(self, status: int, why: str) -> None:
            text = json.dumps({"type": "error", "error": {"type": "invalid_request_error", "message": why}}).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(text)))
            self.end_headers()
            self.wfile.write(text)

        def do_GET(self) -> None:
            if self.path != SPENT_PATH:
                return self._fail(404, "only Claude's messages address is available in the sealed box")
            if not self._allowed():
                return self._fail(401, "wrong token")
            # unsettled first: a call settling between the reads then counts twice, never not at all
            text = json.dumps({"spent_usd": round(ledger.unsettled + ledger.spent, 6), "limit_usd": ledger.limit})
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(text)))
            self.end_headers()
            self.wfile.write(text.encode())

        def _allowed(self) -> bool:
            bearer = (self.headers.get("authorization") or "").removeprefix("Bearer ")
            return token in (self.headers.get("x-api-key"), bearer)

        def do_HEAD(self) -> None:
            self.send_response(404)
            self.end_headers()

        def do_POST(self) -> None:
            length = self.headers.get("content-length") or "0"
            size = int(length) if length.isascii() and length.isdigit() and len(length) < 12 else -1
            if not 0 <= size <= MAX_BODY:
                self.close_connection = True
                return self._fail(400, "the request's length is missing, wrong or over 32 MB")
            raw = self.rfile.read(size)
            if self.path not in PATHS:
                return self._fail(404, "only Claude's messages address is available in the sealed box")
            if not self._allowed():
                return self._fail(401, "wrong token")
            if ledger.stopped:
                return self._fail(403, f"stopped: {ledger.stopped}")
            why, data = refusal(raw)
            if why:
                ledger.refuse(why)
                return self._fail(400, why)
            if data.get("temperature") == 1:            # the default, which newer models reject when it is spelled out
                del data["temperature"]
            with ledger.turn:
                if ledger.stopped:
                    return self._fail(403, f"stopped: {ledger.stopped}")
                # Written out again from what was checked, so Claude can't read the original in some other way.
                wanted = data["max_tokens"]
                data["max_tokens"] = ledger.longest_answer(data["model"], json.dumps(data).encode(), wanted)
                if not data["max_tokens"]:
                    return self._fail(403, f"stopped: {ledger.stopped}")
                checked = json.dumps(data)
                seen = {n for n, prompt in enumerate(asked) if prompt in checked and not _judging(data, judge_model)}
                half = ("with" if marker and marker in checked else "without") if seen else ""
                if half == "with":
                    ledger.with_ |= seen
                else:
                    ledger.without |= seen
                self._pass_on(checked.encode(), data["model"], data["max_tokens"], data["max_tokens"] < wanted, half)

        def _pass_on(self, raw: bytes, model: str, max_tokens: int, shortened: bool, half: str = "") -> None:
            headers = {k: v for k in FORWARDED if (v := self.headers.get(k))}
            betas = [b.strip() for b in (self.headers.get("anthropic-beta") or "").split(",")]
            if known := ",".join(b for b in betas if b.startswith(BETAS)):
                headers["anthropic-beta"] = known
            ledger.open(model, raw, max_tokens)
            try:
                up = send(self.path, raw, {**headers, "x-api-key": key})
            except NotSent as e:
                ledger.not_billed()
                return self._fail(502, f"Claude couldn't be reached: {e}")
            except (OSError, http.client.HTTPException) as e:
                ledger.charge(model, None)              # it may have arrived, so it can't be called free
                return self._fail(502, f"Claude couldn't be reached: {type(e).__name__}")
            meter = Meter(up.kind)
            self.close_connection = True
            listening = self._write(None, up)
            try:
                while chunk := up.body.read1(65536):        # type: ignore[attr-defined]
                    meter.feed(chunk)
                    # A box that hangs up early still owes for the whole reply, so the rest is read for its usage.
                    listening = listening and self._write(chunk, up)
            except (OSError, http.client.HTTPException):
                pass                                        # cut short: usage() then says it can't be read
            finally:
                up.body.close()
            if up.status == 200:
                usage = meter.usage()
                ledger.charge(model, usage, half)
                if shortened and usage and usage["output_tokens"] >= max_tokens and not ledger.stopped:
                    ledger.stop_for_limit()             # the answer was cut short, so it must not be graded
            else:
                ledger.not_billed()

        def _write(self, chunk: bytes | None, up: Upstream) -> bool:
            try:
                if chunk is None:
                    self.send_response(up.status)
                    self.send_header("content-type", up.kind or "application/json")
                    self.send_header("connection", "close")
                    self.end_headers()
                else:
                    self.wfile.write(chunk)
                    self.wfile.flush()
                return True
            except OSError:
                return False

    class Server(ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, request: object, client_address: object) -> None:
            pass                             # a dropped connection; nobody reads what would be printed here

    server = Server(address, Handler)
    return server


def _line(asked: str) -> str:
    """What the script says to each part SkillOpt plays: the one who proposes a rule, the judge, and the worker, who
    does better once the rule is in the skill."""
    if "Respond with exactly one word: PASS or FAIL" in asked:         # claude plugin eval's judge
        return "PASS"
    if "You are SkillOpt's optimizer" in asked:
        return json.dumps([{"op": "add", "content": "PRACTICE LESSON", "rationale": "practice"}])
    learned = "PRACTICE LESSON" in asked
    if "Score how well the response satisfies the rubric" in asked:
        return json.dumps({"score": 1 if learned else 0.2, "reason": "practice"})
    return "PRACTICE LESSON LEARNED" if learned else "PRACTICE ANSWER"


def replay(_path: str, raw: bytes, _headers: dict) -> Upstream:
    """A scripted answer in place of Claude's, for the free practice run."""
    data = json.loads(raw)
    grade = JUDGES_TOOL if _judging(data) else None
    if grade and "tool_result" not in json.dumps(data["messages"][-1]):
        block = {"type": "tool_use", "id": "toolu_practice", "name": grade, "input": {}}
        delta, stop = {"type": "input_json_delta", "partial_json": "{}"}, "tool_use"
    else:
        line = _line(json.dumps(data["messages"]))
        block = {"type": "text", "text": line}
        delta, stop = {"type": "text_delta", "text": line}, "end_turn"
    message = {"id": "msg_practice", "type": "message", "role": "assistant", "model": data["model"],
               "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 5}}
    if not data.get("stream"):
        return Upstream(200, "application/json",
                        io.BytesIO(json.dumps({**message, "content": [block], "stop_reason": stop}).encode()))
    empty = {**block, "text": ""} if "text" in block else block
    events = [{"type": "message_start", "message": {**message, "content": [], "stop_reason": None}},
              {"type": "content_block_start", "index": 0, "content_block": empty},
              {"type": "content_block_delta", "index": 0, "delta": delta},
              {"type": "content_block_stop", "index": 0},
              {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None},
               "usage": {"output_tokens": 5}},
              {"type": "message_stop"}]
    text = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
    return Upstream(200, "text/event-stream", io.BytesIO(text.encode()))


def main() -> None:
    config = json.loads(sys.stdin.readline())
    lock = threading.Lock()

    def report(event: dict) -> None:
        with lock:
            print(json.dumps(event), flush=True)

    send = replay if config.get("replay") else send_to_claude
    ledger = Ledger(float(config["limit_usd"]), report)
    server = make_server(("0.0.0.0", PORT), config["token"], config.get("key", ""), ledger, send,
                         config.get("watch", ""), config.get("prompts", []), config.get("judge_model", ""))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    report({"ready": True})
    # If skillcheck dies and Docker doesn't notice, the relay must not stay up for good.
    end = threading.Timer(MAX_LIFE, os._exit, (1,))
    end.daemon = True
    end.start()
    sys.stdin.read()                                        # returns when skillcheck lets go, or is gone
    ledger.turn.acquire(timeout=LAST_CALL_WAIT)             # kept, so no other call starts


if __name__ == "__main__":
    main()
