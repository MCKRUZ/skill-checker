"""Token use read from Claude Code's session logs, and its cost at API prices."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from skillcheck import session_logs, token_logs
from skillcheck.model_prices import Tokens, cost
from skillcheck.runner import remove_tree
from skillcheck.service.api import Service
from skillcheck.service.protocol import ApiError, Channel
from skillcheck.service.token_usage import TokenUsage
from skillcheck.service.usage import Usage

ALPHA = os.path.join(os.path.abspath(os.sep), "work", "alpha")
BETA = os.path.join(os.path.abspath(os.sep), "work", "beta")


def priced(model: str, tokens: Tokens, **kw) -> float:
    found = cost(model, tokens, **kw)
    assert found is not None, f"{model} has no price"
    return found


def ago(days: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def reply(msg: str, at: str, *, session: str = "s1", cwd: str = ALPHA, model: str = "claude-opus-5-5",
          inp: int = 10, out: int = 100, read: int = 1000, five: int = 0, hour: int = 0, block: str = "text",
          agent: bool = False, speed: str = "standard", geo: str = "global", **extra) -> str:
    """One line of a reply as Claude Code logs it: each content block of a reply is its own line, same usage."""
    usage = {"input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": read,
             "cache_creation_input_tokens": five + hour,
             "cache_creation": {"ephemeral_5m_input_tokens": five, "ephemeral_1h_input_tokens": hour},
             "speed": speed, "inference_geo": geo, "service_tier": "standard"}
    return json.dumps({"type": "assistant", "timestamp": at, "cwd": cwd, "sessionId": session, "isSidechain": agent,
                       "requestId": "req_" + msg, "uuid": f"u-{msg}-{block}",
                       "message": {"id": msg, "model": model, "role": "assistant", "usage": usage,
                                   "content": [{"type": block, "text": "secret words never kept"}]}, **extra})


def title(kind: str, text: str, session: str = "s1") -> str:
    field = {"custom-title": "customTitle", "ai-title": "aiTitle"}[kind]
    return json.dumps({"type": kind, field: text, "sessionId": session})


def skill_run(tool_id: str, at: str, session: str = "s1") -> str:
    return json.dumps({"type": "assistant", "timestamp": at, "cwd": ALPHA, "sessionId": session, "uuid": "k-" + tool_id,
                       "message": {"role": "assistant", "content": [
                           {"type": "tool_use", "id": tool_id, "name": "Skill", "input": {"skill": "tdd"}}]}})


class Sink:
    def write(self, text: str) -> None:
        pass

    def flush(self) -> None:
        pass


class FakeJob:
    def step(self, text: str, **_extra) -> None:
        pass

    def cancelled(self) -> bool:
        return False


class PricesTest(unittest.TestCase):
    def test_each_kind_of_token_is_priced_at_its_own_rate(self) -> None:
        tokens = Tokens(input=1_000_000, output=1_000_000, cache_read=1_000_000, cache_5m=1_000_000,
                        cache_1h=1_000_000)
        # Opus 5.5: $4 in, $20 out, $0.20 cache read, 1.25x and 2x input for the two cache writes
        self.assertAlmostEqual(priced("claude-opus-5-5", tokens), 4 + 20 + 0.20 + 5 + 8)
        self.assertAlmostEqual(priced("claude-haiku-4-5-20251001", Tokens(input=1_000_000)), 1.0)

    def test_speed_region_and_long_prompts_change_the_price_only_where_the_price_list_says(self) -> None:
        million = Tokens(output=1_000_000)
        self.assertAlmostEqual(priced("claude-opus-5-5", million, speed="fast"), 40)
        self.assertIsNone(cost("claude-sonnet-5-5", million, speed="fast"), "no fast price: no guessed one")
        self.assertAlmostEqual(priced("claude-opus-5-5", million, geo="us"), 22)
        self.assertAlmostEqual(priced("claude-haiku-4-5", million, geo="us"), 5, msg="US-only costs more only from 4.6 on")
        self.assertAlmostEqual(priced("claude-haiku-5-5", million, long=True), 2.5)
        self.assertAlmostEqual(priced("claude-opus-5-5", million, long=True), 20)

    def test_the_newest_opus_and_sonnet_are_priced(self) -> None:
        each = Tokens(input=1_000_000, output=1_000_000, cache_read=1_000_000, cache_5m=1_000_000, cache_1h=1_000_000)
        self.assertAlmostEqual(cost("claude-opus-5-6", each), 4 + 20 + 0.20 + 5 + 8)
        self.assertAlmostEqual(cost("claude-sonnet-5-6", each), 2 + 10 + 0.10 + 2.50 + 4)
        million = Tokens(input=1_000_000)
        self.assertAlmostEqual(cost("claude-opus-5-6", million, speed="fast"), 8)
        self.assertIsNone(cost("claude-sonnet-5-6", million, speed="fast"), "no fast price listed")

    def test_a_model_without_a_listed_price_has_none(self) -> None:
        self.assertIsNone(cost("claude-3-5-haiku-20241022", Tokens(input=5)))
        self.assertIsNone(cost("some-other-model", Tokens(input=5)))


class ReaderTest(unittest.TestCase):
    def test_a_reply_line_gives_its_tokens_and_never_its_words(self) -> None:
        found = token_logs.in_line(reply("m1", "2026-12-01T10:00:00Z", five=5, hour=7).encode())
        self.assertEqual(len(found), 1)
        r = found[0]
        self.assertEqual((r.key, r.session, r.model), ("m1:req_m1", "s1", "claude-opus-5-5"))
        self.assertEqual(r.tokens, Tokens(input=10, output=100, cache_read=1000, cache_5m=5, cache_1h=7))
        self.assertNotIn("secret", repr(r))

    def test_the_total_written_to_the_cache_wins_over_a_split_that_falls_short(self) -> None:
        # A real reply (2026-12-16): 3,735 tokens written, but the split names only 851 of them, all for an hour.
        # The part the split leaves out is kept at the dearer one-hour rate, as the box's relay does.
        line = json.loads(reply("m1", "2026-12-01T10:00:00Z", inp=4, read=777_483, hour=851))
        line["message"]["usage"]["cache_creation_input_tokens"] = 3_735
        r = token_logs.in_line(json.dumps(line).encode())[0]
        self.assertEqual((r.tokens.cache_5m, r.tokens.cache_1h), (0, 3_735))
        self.assertEqual(r.tokens.prompt, 4 + 777_483 + 3_735)
        line["message"]["usage"]["cache_creation"] = {"ephemeral_5m_input_tokens": 500, "ephemeral_1h_input_tokens": 0}
        self.assertEqual(token_logs.in_line(json.dumps(line).encode())[0].tokens.cache_5m, 500)

    def test_placeholder_replies_errors_and_other_lines_are_not_replies(self) -> None:
        lines = [reply("m1", "2026-12-01T10:00:00Z", model="<synthetic>"),
                 reply("m2", "2026-12-01T10:00:00Z", isApiErrorMessage=True),
                 reply("m3", "2026-12-01T10:00:00Z", inp=0, out=0, read=0),
                 json.dumps({"type": "user", "message": {"content": "what does usage mean"}})]
        self.assertEqual([f for line in lines for f in token_logs.in_line(line.encode())], [])

    def test_session_names_are_read(self) -> None:
        self.assertEqual(token_logs.in_line(title("custom-title", " Fix the build ").encode()),
                         [token_logs.Title("s1", "custom", "Fix the build")])


class TokenStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-tokens-"))
        self.addCleanup(remove_tree, self.tmp)
        self.root = self.tmp / "projects"
        self.alpha = self.root / "C--work-alpha"
        self.service = Service(Channel(Sink()), home=self.tmp / "home", makers=[], claude_home=self.tmp)
        self.addCleanup(self.service.store.close)
        self.tokens = TokenUsage(self.service.store, self.root, pause=0)

    def write(self, path: Path, *lines: str) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="") as f:
            f.write("\n".join(lines) + "\n")
        return path

    def scan(self) -> dict:
        return self.tokens.scan(FakeJob())

    def test_a_reply_logged_over_several_lines_and_copied_into_another_log_counts_once(self) -> None:
        at = ago(1)
        lines = [reply("m1", at, block=b) for b in ("thinking", "text", "tool_use")]
        self.write(self.alpha / "s1.jsonl", *lines)
        self.write(self.alpha / "s2.jsonl", lines[0], reply("m2", at, session="s2", inp=1, out=2, read=3))
        self.scan()
        total = self.tokens.overview(30)["total"]
        self.assertEqual((total["replies"], total["input"], total["output"], total["cache_read"]), (2, 11, 102, 1003))

    def test_a_new_way_of_reading_reads_every_log_again_and_corrects_what_was_kept(self) -> None:
        line = json.loads(reply("m1", ago(1), hour=851))
        line["message"]["usage"]["cache_creation_input_tokens"] = 3_735
        self.write(self.alpha / "s1.jsonl", json.dumps(line))
        self.scan()
        # As an older reader left it: the short split kept, and the log marked as read to its end.
        self.service.store._db.execute("UPDATE token_replies SET cache_1h = 851")
        self.service.store.set_setting("tokens.reader", token_logs.READER - 1)
        self.scan()
        self.assertEqual(self.tokens.overview(30)["total"]["replies"], 1)
        self.assertEqual(self.service.store.one("SELECT cache_1h FROM token_replies")["cache_1h"], 3_735)
        self.assertEqual(self.service.store.get_setting("tokens.reader"), token_logs.READER)

    def test_a_helper_agents_tokens_count_for_the_session_that_started_it(self) -> None:
        at = ago(1)
        self.write(self.alpha / "s1.jsonl", reply("m1", at))
        self.write(self.alpha / "s1" / "subagents" / "agent-a.jsonl",
                   reply("a1", at, agent=True, model="claude-haiku-5-5", out=50, read=0))
        self.scan()
        page = self.tokens.sessions(30)
        self.assertEqual([s["session"] for s in page["sessions"]], ["s1"])
        detail = self.tokens.session("s1")
        self.assertEqual(detail["total"]["output"], 150)
        self.assertEqual(detail["agent_tokens"], 60)
        self.assertEqual([m["model"] for m in detail["by_model"]], ["claude-opus-5-5", "claude-haiku-5-5"])

    def test_logs_already_read_for_skill_runs_still_give_their_tokens(self) -> None:
        self.write(self.alpha / "s1.jsonl", skill_run("toolu_1", ago(1)), reply("m1", ago(1)))
        Usage(self.service.store, self.root, pause=0).scan(FakeJob())
        self.scan()
        self.assertEqual(self.tokens.overview(0)["total"]["replies"], 1)
        self.assertEqual([s["name"] for s in self.tokens.session("s1")["skills"]], ["tdd"])

    def test_reading_again_adds_only_what_is_new(self) -> None:
        log = self.write(self.alpha / "s1.jsonl", reply("m1", ago(1)))
        self.assertEqual(self.scan()["replies"], 1)
        self.assertEqual(self.scan()["read"], 0)
        self.write(log, reply("m2", ago(1)))
        self.assertEqual(self.scan()["replies"], 1)
        self.assertEqual(self.tokens.overview(0)["total"]["replies"], 2)
        self.assertEqual(self.tokens.state()["unread_bytes"], 0)

    def test_totals_follow_the_window_and_unpriced_models_are_not_priced(self) -> None:
        self.write(self.alpha / "s1.jsonl", reply("m1", ago(1), inp=1_000_000, out=0, read=0),
                   reply("m2", ago(100), inp=1_000_000, out=0, read=0),
                   reply("m3", ago(2), model="claude-3-5-haiku-20241022", inp=7, out=0, read=0))
        self.scan()
        month = self.tokens.overview(30)
        self.assertAlmostEqual(month["total"]["cost"], 4.0)
        self.assertEqual(month["total"]["unpriced"], 7)
        self.assertAlmostEqual(self.tokens.overview(0)["total"]["cost"], 8.0)
        self.assertAlmostEqual(self.tokens.badge()["cost"], 4.0)
        self.assertEqual(len(month["by_hour"]), 24)

    def test_days_and_hours_are_the_users_own(self) -> None:
        at = ago(1)
        self.write(self.alpha / "s1.jsonl", reply("m1", at))
        self.scan()
        local = datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone()
        overview = self.tokens.overview(7)
        self.assertEqual([d["day"] for d in overview["by_day"]], [local.strftime("%Y-%m-%d")])
        self.assertEqual([h["hour"] for h in overview["by_hour"] if h["replies"]], [local.hour])

    def test_sessions_are_named_and_listed_newest_first(self) -> None:
        self.write(self.alpha / "s1.jsonl", title("ai-title", "Claude's name"), reply("m1", ago(3)),
                   title("custom-title", "Fix the build"))
        self.write(self.root / "C--work-beta" / "s2.jsonl", reply("m2", ago(1), session="s2", cwd=BETA))
        self.scan()
        page = self.tokens.sessions(30)
        self.assertEqual([(s["session"], s["title"]) for s in page["sessions"]], [("s2", ""), ("s1", "Fix the build")])
        self.assertEqual([s["session"] for s in self.tokens.sessions(30, project=BETA)["sessions"]], ["s2"])
        projects = self.tokens.projects(30)
        self.assertEqual(sorted(p["project"] for p in projects), sorted([ALPHA, BETA]))

    def test_every_session_is_sent_so_a_filter_cannot_miss_one(self) -> None:
        for i in range(60):
            self.write(self.alpha / f"n{i}.jsonl", reply(f"m{i}", ago(1), session=f"n{i}"))
        self.scan()
        sessions = self.tokens.sessions(30)["sessions"]
        self.assertEqual(len(sessions), 60)
        self.assertTrue(all(s["replies"] == 1 for s in sessions), "each comes with its own total")

    def test_a_session_belongs_to_the_one_project_it_started_in_whatever_folder_it_moved_to(self) -> None:
        sub = os.path.join(ALPHA, "app", "src")
        self.write(self.alpha / "s1.jsonl", title("custom-title", "Named first"), reply("m2", ago(1), cwd=sub),
                   reply("m3", ago(0.5), cwd=BETA))
        self.write(self.root / "C--work-beta" / "s2.jsonl", reply("m4", ago(1), session="s2", cwd=BETA))
        self.scan()
        # the session's first reply is read last, from a helper agent's log
        self.write(self.alpha / "s1" / "subagents" / "agent-a.jsonl", reply("a1", ago(2), agent=True))
        self.scan()
        self.assertEqual(self.tokens.session("s1")["project"], ALPHA)
        month = self.tokens.overview(30)
        self.assertEqual((month["sessions"], month["projects"]), (2, 2))
        projects = {p["project"]: p for p in self.tokens.projects(30)}
        self.assertEqual(sorted(projects), sorted([ALPHA, BETA]))
        self.assertEqual(projects[ALPHA]["replies"], 3, "every reply of the session counts where it started")
        for p in projects.values():
            listed = self.tokens.sessions(30, project=p["project"])
            self.assertEqual(p["sessions"], len(listed["sessions"]), f"{p['project']}: the count matches the list it opens")

    def test_the_page_asks_through_the_service(self) -> None:
        handlers = self.service.handlers()
        with self.assertRaises(ApiError):
            handlers["tokens.overview"]({"days": 12})
        self.assertEqual(handlers["tokens.overview"]({"days": 0})["total"]["replies"], 0)
        with self.assertRaises(ApiError):
            handlers["tokens.session"]({"session": "nope"})

    def test_session_logs_reader_still_reads_skill_runs_by_default(self) -> None:
        log = self.write(self.alpha / "s1.jsonl", skill_run("toolu_9", ago(1)), reply("m1", ago(1)))
        events, _ = session_logs.read_new(log, 0)
        self.assertEqual([e.id for e in events], ["toolu_9"])


if __name__ == "__main__":
    unittest.main()
