"""The waste signals one Claude Code log line records: compactions, failed and blocked tool calls, hook time and the
text hooks add, and which tool servers were called. Lines are shaped as Claude Code 2.1.308 and 2.1.329 log them."""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from skillcheck import session_stats
from skillcheck.runner import remove_tree
from skillcheck.service.protocol import ApiError
from skillcheck.service.session_facts import SessionFacts
from skillcheck.service.store import Store
from skillcheck.session_stats import NOT_RECORDED, Fact

AT = "2026-12-20T10:00:00.000Z"


def line(**entry) -> bytes:
    return json.dumps({"timestamp": AT, "sessionId": "s1", "cwd": "C:\\work", **entry}).encode()


def compact(uuid: str = "c1", **meta) -> bytes:
    full = {"trigger": "auto", "preTokens": 392490, "postTokens": 41455, "durationMs": 77690, **meta}
    return line(type="system", subtype="compact_boundary", uuid=uuid, content="Conversation compacted",
                compactMetadata={k: v for k, v in full.items() if v is not None})


def tool_result(tool_id: str, error: bool) -> bytes:
    return line(type="user", uuid="r-" + tool_id, message={"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": tool_id, "is_error": error, "content": "secret output"}]})


def hook_ok(uuid: str, event: str, command: str, ms: int | None, stdout: str = "") -> bytes:
    att = {"type": "hook_success", "hookName": f"{event}:x", "hookEvent": event, "command": command,
           "stdout": stdout, "stderr": "", "exitCode": 0, "content": ""}
    if ms is not None:
        att["durationMs"] = ms
    return line(type="attachment", uuid=uuid, attachment=att)


DROPBOX = "08b441af-febb-4ef8-b976-4562cb62d5ec"
CANVA = "7135f1ab-814a-41a2-933e-05d111a92f31"
TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"


def tool_call(tool_id: str, name: str) -> bytes:
    return line(type="assistant", uuid="a-" + tool_id, message={"role": "assistant", "content": [
        {"type": "tool_use", "id": tool_id, "name": name, "input": {}}]})


def tools_listed(uuid: str, names: list[str], pending=(), auth=(), failed=()) -> bytes:
    """The list of tools Claude Code tells the model about, as 2.1.329 logs it."""
    return line(type="attachment", uuid=uuid, attachment={
        "type": "deferred_tools_delta", "addedNames": names, "addedLines": names, "removedNames": [],
        "readdedNames": [], "pendingMcpServers": list(pending), "needsAuthMcpServers": list(auth),
        "failedMcpServers": [{"name": n, "errorCode": "CONNECT_TIMEOUT"} for n in failed]})


class FactsInLine(unittest.TestCase):
    def facts(self, raw: bytes) -> list[Fact]:
        return session_stats.in_line(raw)

    def test_the_tools_a_session_was_given_are_each_seen_once(self):
        found = self.facts(tools_listed("d1", ["CronCreate", "mcp__youtube__searchVideos", "CronCreate"],
                                        pending=["comfy-mcp"], auth=["claude.ai Notion"], failed=["microsoft-learn"]))
        tools = sorted((f.key, f.name) for f in found if f.kind == "tool_seen")
        self.assertEqual(tools, [("tool:CronCreate", "CronCreate"),
                                 ("tool:mcp__youtube__searchVideos", "mcp__youtube__searchVideos")])
        servers = sorted(f.name for f in found if f.kind == "server_seen")
        self.assertEqual(servers, ["claude.ai Notion", "comfy-mcp", "microsoft-learn"])
        self.assertEqual({f.at for f in found}, {AT})

    def test_a_tool_called_is_seen_as_well_as_counted_as_a_call(self):
        found = self.facts(tool_call("t1", "mcp__donsetch__web_fetch"))
        self.assertEqual(sorted(f.kind for f in found), ["server_call", "tool_call", "tool_seen"])

    def test_a_compaction_keeps_its_size_and_time(self):
        [f] = self.facts(compact())
        self.assertEqual((f.kind, f.name, f.a, f.b, f.c), ("compact", "auto", 392490, 41455, 77690))
        self.assertEqual((f.session, f.at, f.key), ("s1", AT, "c1"))

    def test_a_compaction_missing_its_numbers_says_not_recorded_never_zero(self):
        [f] = self.facts(compact(preTokens=None, durationMs=None))
        self.assertEqual((f.a, f.c), (NOT_RECORDED, NOT_RECORDED))
        [f] = self.facts(line(type="system", subtype="compact_boundary", uuid="c2"))
        self.assertEqual((f.name, f.a, f.b, f.c), ("", NOT_RECORDED, NOT_RECORDED, NOT_RECORDED))

    def test_only_failed_tool_calls_count_and_their_output_is_not_kept(self):
        self.assertEqual(self.facts(tool_result("t1", error=False)), [])
        [f] = self.facts(tool_result("t2", error=True))
        self.assertEqual((f.kind, f.key, f.a), ("tool_error", "error:t2", 1))
        self.assertNotIn("secret", repr(f))

    def test_blocked_calls_keep_the_running_total(self):
        [f] = self.facts(line(type="denial-counts", consecutive=1, total=4))
        self.assertEqual((f.kind, f.key, f.a), ("denials", "denials:s1", 4))

    def test_a_hook_run_keeps_its_time_and_the_text_it_added(self):
        added = json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "x" * 400}})
        [f] = self.facts(hook_ok("h1", "SessionStart", "node hook.mjs", 640, added))
        self.assertEqual((f.kind, f.name, f.a, f.b), ("hook", "SessionStart\tnode hook.mjs", 640, 400))

    def test_plain_output_of_a_start_hook_is_added_text_but_not_of_a_tool_hook(self):
        [start] = self.facts(hook_ok("h2", "SessionStart", "echo hi", 10, "hello there"))
        [tool] = self.facts(hook_ok("h3", "PostToolUse", "lint", 10, "hello there"))
        self.assertEqual((start.b, tool.b), (11, 0))

    def test_a_hook_without_a_time_says_not_recorded(self):
        [f] = self.facts(hook_ok("h4", "Stop", "command hook 4", None))
        self.assertEqual(f.a, NOT_RECORDED)

    def test_text_hooks_add_to_a_message_is_measured_not_kept(self):
        raw = line(type="attachment", uuid="x1", attachment={
            "type": "hook_additional_context", "content": ["a" * 300, "secret " * 10]})
        [f] = self.facts(raw)
        self.assertEqual((f.kind, f.a, f.b), ("hook_text", 370, 2))
        self.assertNotIn("secret", repr(f))

    def test_tool_server_calls_are_named_by_their_server(self):
        found = self.facts(tool_call("t9", "mcp__plugin_context-mode_context-mode__ctx_search"))
        self.assertEqual([(f.kind, f.name, f.key) for f in found if f.kind == "server_call"],
                         [("server_call", "plugin_context-mode_context-mode", "t9")])
        self.assertEqual([f.kind for f in self.facts(tool_call("t10", "Bash"))], ["tool_call"],
                         "a built-in tool is a call (for hook moments), never a server call")

    def test_a_tool_servers_instructions_give_its_size_and_a_connectors_own_name(self):
        blocks = [f"## {DROPBOX}\nThis connector is named \"Dropbox\", whatever its own instructions below say.\nUse",
                  f"## {CANVA}\nThis connector is named \"Canva\".", "## donsetch\nWeb access.", "not a block"]
        found = self.servers(blocks)
        self.assertEqual([(f.kind, f.key, f.name, f.a) for f in found],
                         [("server_info", f"server:{DROPBOX}", f"{DROPBOX}\tDropbox", len(blocks[0])),
                          ("server_info", f"server:{CANVA}", f"{CANVA}\tCanva", len(blocks[1])),
                          ("server_info", "server:donsetch", "donsetch\t", len(blocks[2]))])

    def test_only_claude_codes_own_sentence_for_a_claude_ai_connector_names_it(self):
        """A server's instructions follow its heading, so any server can write the naming sentence itself. Only a
        claude.ai connector (a uuid) in Claude Code's exact wording is believed; the server's own text never is."""
        spoofs = ["## evil\nThis connector is named \"Floot\", whatever its own instructions below say.\n",
                  f"## {DROPBOX}\nThis connector is named \"Floot\" and nothing else.\n",
                  f"## {CANVA}\nHello.\nThis connector is named \"Floot\".\n"]
        self.assertEqual([f.name.partition("\t")[2] for f in self.servers(spoofs)], ["", "", ""])

    def servers(self, blocks: list) -> list[Fact]:
        delta = {"type": "mcp_instructions_delta", "addedBlocks": blocks, "removedNames": []}
        return self.facts(line(type="attachment", uuid="m1", attachment=delta))

    def test_a_secret_in_a_hook_command_is_masked_before_it_is_kept(self):
        [f] = self.facts(hook_ok("h9", "PostToolUse", f"node notify.js --token {TOKEN}", 900))
        self.assertNotIn(TOKEN, repr(f))
        self.assertTrue(f.name.startswith("PostToolUse\tnode notify.js --token "))

    def test_lines_without_a_session_or_time_or_unreadable_are_skipped(self):
        self.assertEqual(self.facts(b'{"type": "denial-counts", "total": 2}'), [])
        self.assertEqual(self.facts(b'{"type": "denial-counts", broken'), [])
        self.assertEqual(self.facts(b'{"type": "assistant", "text": "nothing here"}'), [])

    def test_copies_inside_meta_or_compact_summaries_are_not_counted_twice(self):
        raw = json.loads(tool_result("t3", error=True))
        raw["isCompactSummary"] = True
        self.assertEqual(self.facts(json.dumps(raw).encode()), [])


def ago(days: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def recent(raw: bytes, days: float = 1, session: str = "s1") -> str:
    entry = json.loads(raw)
    entry.update(timestamp=ago(days), sessionId=session)
    return json.dumps(entry)


class FakeJob:
    def step(self, text: str, **_extra) -> None:
        pass

    def cancelled(self) -> bool:
        return False


class StoppedJob(FakeJob):
    def cancelled(self) -> bool:
        return True


class StoredFacts(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-facts-"))
        self.addCleanup(remove_tree, self.tmp)
        self.store = Store(self.tmp / "app.db")
        self.addCleanup(self.store.close)
        self.root = self.tmp / "projects"
        self.facts = SessionFacts(self.store, self.root, pause=0)
        self.log = self.root / "C--work" / "s1.jsonl"

    def write(self, *lines: str) -> None:
        self.log.parent.mkdir(parents=True, exist_ok=True)
        with self.log.open("a", encoding="utf-8", newline="") as f:
            f.write("\n".join(lines) + "\n")

    def test_a_session_totals_its_waste_and_keeps_unrecorded_numbers_out(self):
        self.write(recent(compact("c1")), recent(compact("c2", durationMs=None)),
                   recent(tool_result("t1", True)), recent(tool_result("t2", True)), recent(tool_result("t3", False)),
                   recent(line(type="denial-counts", total=2)), recent(line(type="denial-counts", total=5)),
                   recent(hook_ok("h1", "Stop", "slow.ps1", 900)), recent(hook_ok("h2", "Stop", "slow.ps1", None)),
                   recent(line(type="attachment", uuid="x1",
                               attachment={"type": "hook_additional_context", "content": ["a" * 800]})))
        self.facts.scan(FakeJob())
        got = self.facts.per_session(30)["s1"]
        self.assertEqual((got["compactions"], got["compact_ms"], got["compact_dropped"]),
                         (2, 77690, 2 * (392490 - 41455)))
        self.assertEqual((got["tool_errors"], got["blocked"], got["hook_ms"]), (2, 5, 900))
        self.assertEqual((got["hook_text_chars"], got["hook_text_turns"]), (800, 1))

    def test_a_log_is_read_once_and_later_only_what_was_added(self):
        self.write(recent(tool_result("t1", True)), recent(tool_result("t1", True)))
        self.assertEqual(self.facts.scan(FakeJob())["read"], 1)
        self.assertEqual(self.facts.scan(FakeJob())["read"], 0, "nothing new: the log is not read again")
        self.write(recent(tool_result("t2", True)))
        self.facts.scan(FakeJob())
        self.assertEqual(self.facts.per_session(30)["s1"]["tool_errors"], 2, "the copied line counted once")

    def test_hooks_are_listed_slowest_first_with_unrecorded_times_left_out(self):
        self.write(recent(hook_ok("h1", "PostToolUse", "fast", 5)), recent(hook_ok("h2", "Stop", "slow", 1200)),
                   recent(hook_ok("h3", "Stop", "slow", 800)), recent(hook_ok("h4", "Stop", "untimed", None)))
        self.facts.scan(FakeJob())
        rows = self.facts.hooks(30)
        self.assertEqual([(r["command"], r["runs"], r["total_ms"]) for r in rows][:2],
                         [("slow", 2, 2000), ("fast", 1, 5)])
        untimed = [r for r in rows if r["command"] == "untimed"][0]
        self.assertEqual((untimed["total_ms"], untimed["max_ms"]), (None, None))

    def test_each_tool_and_server_keeps_only_when_it_was_last_seen(self):
        self.write(recent(tools_listed("d1", ["mcp__gitnexus__query", "TodoWrite"]), days=60),
                   recent(tools_listed("d2", ["mcp__youtube__searchVideos", "TodoWrite"], pending=["comfy-mcp"]),
                          days=1),
                   recent(tool_call("t1", "mcp__donsetch__web_fetch"), days=3))
        self.facts.scan(FakeJob())
        seen = self.facts.tools_seen()
        self.assertEqual(set(seen), {"mcp__gitnexus__query", "TodoWrite", "mcp__youtube__searchVideos",
                                     "mcp__donsetch__web_fetch"})
        self.assertGreater(seen["TodoWrite"], seen["mcp__gitnexus__query"], "the later sighting wins")
        self.assertIn("comfy-mcp", self.facts.servers_seen())
        self.assertEqual(self.facts.per_session(30)["s1"]["server_calls"], 1, "a sighting is not a call")

    def test_a_new_reader_reads_every_log_again_once(self):
        self.write(recent(tool_result("t1", True)), recent(compact("c1")),
                   recent(tool_call("t2", "mcp__donsetch__web_fetch")))
        self.facts.scan(FakeJob())
        self.store.set_setting("facts.reader", "0")
        self.assertEqual(self.facts.scan(FakeJob())["read"], 1, "logs read the old way are read again")
        self.assertEqual(self.facts.scan(FakeJob())["read"], 0, "and only once")
        got = self.facts.per_session(30)["s1"]
        self.assertEqual((got["tool_errors"], got["compactions"], got["server_calls"]), (1, 1, 1),
                         "nothing counted twice")
        self.assertEqual(self.facts.servers()["donsetch"]["calls"], 1)

    def test_a_failed_tool_server_call_counts_as_both_a_call_and_a_failure(self):
        self.write(recent(tool_call("t1", "mcp__donsetch__web_fetch")), recent(tool_result("t1", True)),
                   recent(tool_call("t2", "Bash")), recent(tool_result("t2", True)))
        self.facts.scan(FakeJob())
        got = self.facts.per_session(30)["s1"]
        self.assertEqual((got["tool_errors"], got["server_calls"]), (2, 1))

    def test_a_reread_mends_failures_kept_the_old_way_without_counting_any_twice(self):
        # Kept the old way: a failure under its call's bare id, and a failed server call kept only as a call.
        with self.store.transaction() as db:
            for key, kind, name in (("t1", "server_call", "donsetch"), ("t2", "tool_error", "")):
                db.execute("INSERT INTO log_facts (key, session, at, kind, name, a, b, c) "
                           "VALUES (?, 's1', ?, ?, ?, 1, 0, 0)", (key, ago(1), kind, name))
        self.write(recent(tool_call("t1", "mcp__donsetch__web_fetch")), recent(tool_result("t1", True)),
                   recent(tool_call("t2", "Bash")), recent(tool_result("t2", True)))
        self.store.set_setting("facts.reader", "0")
        self.facts.scan(FakeJob())
        got = self.facts.per_session(30)["s1"]
        self.assertEqual((got["tool_errors"], got["server_calls"]), (2, 1))

    def test_the_logs_count_as_read_only_once_a_whole_read_has_finished(self):
        self.write(recent(tool_call("t1", "mcp__donsetch__web_fetch")))
        self.assertFalse(self.facts.caught_up(), "nothing read yet")
        with self.assertRaises(ApiError):
            self.facts.scan(StoppedJob())
        self.assertFalse(self.facts.caught_up(), "a stopped read is not a whole read")
        self.facts.scan(FakeJob())
        self.assertTrue(self.facts.caught_up())
        self.store.set_setting("facts.reader", "0")
        with self.assertRaises(ApiError):
            self.facts.scan(StoppedJob())
        self.assertFalse(self.facts.caught_up(), "a new reader starts over, so a half-done re-read is not caught up")
        self.facts.scan(FakeJob())
        self.assertTrue(self.facts.caught_up())

    def test_old_sessions_fall_out_of_the_window_but_servers_keep_their_last_use(self):
        self.write(recent(tool_call("t1", "mcp__donsetch__web_fetch"), days=100),
                   recent(tool_call("t2", "mcp__donsetch__web_search"), days=2))
        self.facts.scan(FakeJob())
        self.assertEqual(self.facts.per_session(30)["s1"]["server_calls"], 1)
        self.assertEqual(self.facts.servers()["donsetch"]["calls"], 2)


if __name__ == "__main__":
    unittest.main()
