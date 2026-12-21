"""How often a hook's moment happened and how long the hooks at it made Claude wait, from Claude Code's logs: each
moment counted once, the wait being its slowest hook (Claude Code runs a moment's hooks in parallel), and a
project's hook counted only in that project's sessions. Reads and writes a temp folder only."""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from skillcheck import session_stats
from skillcheck.runner import remove_tree
from skillcheck.service.hook_moments import moment
from skillcheck.service.session_facts import SessionFacts
from skillcheck.service.store import Store
from skillcheck.session_stats import Fact

WORK = "C:\\work"
OTHER = "C:\\other"


def ago(days: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def line(cwd: str = WORK, days: float = 1, **entry) -> bytes:
    return json.dumps({"timestamp": ago(days), "sessionId": "s1", "cwd": cwd, **entry},
                      separators=(",", ":")).encode()


def call(tool_id: str, name: str, cwd: str = WORK, days: float = 1) -> bytes:
    return line(cwd, days, type="assistant", uuid="a-" + tool_id, message={"role": "assistant", "content": [
        {"type": "tool_use", "id": tool_id, "name": name, "input": {}}]})


def hook_ran(uuid: str, hook_name: str, moment_id: str, ms: int, cwd: str = WORK) -> bytes:
    event = hook_name.split(":")[0]
    return line(cwd, type="attachment", uuid=uuid, attachment={
        "type": "hook_success", "hookName": hook_name, "hookEvent": event, "toolUseID": moment_id,
        "command": "command hook 1", "durationMs": ms, "exitCode": 0, "stdout": "", "stderr": ""})


def answered(uuid: str, times: list[int], cwd: str = WORK) -> bytes:
    return line(cwd, type="system", subtype="stop_hook_summary", uuid=uuid, toolUseID="m-" + uuid,
                hookCount=len(times), hookInfos=[{"command": f"command hook {i}", "durationMs": t}
                                                 for i, t in enumerate(times, 1)])


class Job:
    def step(self, *a, **k) -> None:
        pass

    def cancelled(self) -> bool:
        return False


class FactsTest(unittest.TestCase):
    def test_every_tool_call_is_one_fact_with_its_tool_and_folder(self):
        logged = call("t1", "Bash")
        self.assertIn(Fact(key="call:t1", session="s1", at=json.loads(logged)["timestamp"], kind="tool_call",
                           name="Bash\tC:\\work"), session_stats.in_line(logged))

    def test_a_tool_server_call_still_counts_its_server(self):
        kinds = sorted(f.kind for f in session_stats.in_line(call("t2", "mcp__github__get_me")))
        self.assertEqual(kinds, ["server_call", "tool_call", "tool_seen"])

    def test_an_answers_hook_summary_gives_its_slowest_hook_and_how_many_ran(self):
        [stop] = session_stats.in_line(answered("u1", [100, 900, 300]))
        self.assertEqual((stop.kind, stop.key, stop.name, stop.a, stop.b), ("stop", "stop:m-u1", WORK, 900, 3))

    def test_a_hook_run_also_marks_its_moment(self):
        found = session_stats.in_line(hook_ran("h1", "PostToolUse:Bash", "t1", 250))
        [m] = [f for f in found if f.kind == "hook_moment"]
        self.assertEqual((m.key, m.name, m.a), ("moment:PostToolUse:t1", "PostToolUse:Bash\tC:\\work", 250))
        self.assertIn("hook", {f.kind for f in found}, "the per-hook fact the setup page reads stays")


class MomentTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-moments-"))
        self.addCleanup(remove_tree, self.tmp)
        self.store = Store(self.tmp / "app.db")
        self.addCleanup(self.store.close)
        self.facts = SessionFacts(self.store, self.tmp / "projects", pause=0)

    def read(self, *lines: bytes) -> None:
        log = self.tmp / "projects" / "C--work" / "s1.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_bytes(b"\n".join(lines) + b"\n")
        self.facts.scan(Job())

    def test_a_tool_moment_counts_each_matching_tool_call_once(self):
        self.read(call("t1", "Bash"), call("t2", "Bash"), call("t3", "Bash"), call("t4", "Edit"),
                  hook_ran("h1", "PostToolUse:Bash", "t1", 100), hook_ran("h2", "PostToolUse:Bash", "t1", 200))
        self.assertEqual(moment(self.store, "PostToolUse", "Bash", None)["happened"], 3)
        self.assertEqual(moment(self.store, "PostToolUse", "Edit|Write", None)["happened"], 1)
        self.assertEqual(moment(self.store, "PreToolUse", "", None)["happened"], 4)
        self.assertEqual(moment(self.store, "PreToolUse", "*", None)["happened"], 4)

    def test_the_wait_is_the_slowest_hook_of_each_moment_never_their_sum(self):
        self.read(call("t1", "Bash"), call("t2", "Bash"),
                  hook_ran("h1", "PostToolUse:Bash", "t1", 100), hook_ran("h2", "PostToolUse:Bash", "t1", 200),
                  hook_ran("h3", "PostToolUse:Bash", "t1", 900), hook_ran("h4", "PostToolUse:Bash", "t2", 300),
                  hook_ran("h5", "PostToolUse:Edit", "t9", 5000))
        wait = moment(self.store, "PostToolUse", "Bash", None)["wait"]
        self.assertEqual((wait["moments"], wait["typical_ms"], wait["worst_ms"], wait["exact"]),
                         (2, 600, 900, False), "only moments with a record count, and they may be missing hooks")

    def test_the_wait_after_an_answer_is_exact_from_claude_codes_summary(self):
        self.read(answered("u1", [100, 900]), answered("u2", [50, 150]))
        got = moment(self.store, "Stop", "", None)
        self.assertEqual(got["happened"], 2)
        self.assertEqual((got["wait"]["typical_ms"], got["wait"]["worst_ms"], got["wait"]["exact"]), (525, 900, True))

    def test_a_project_hook_counts_only_its_projects_sessions(self):
        self.read(call("t1", "Bash"), call("t2", "Bash", cwd=WORK + "\\app"), call("t3", "Bash", cwd=OTHER),
                  answered("u1", [100], cwd=OTHER))
        self.assertEqual(moment(self.store, "PostToolUse", "Bash", Path(WORK))["happened"], 2)
        self.assertEqual(moment(self.store, "PostToolUse", "Bash", None)["happened"], 3)
        self.assertEqual(moment(self.store, "Stop", "", Path(WORK))["happened"], 0)

    def test_compactions_count_for_the_moment_before_one(self):
        compact = line(type="system", subtype="compact_boundary", uuid="c1",
                       compactMetadata={"trigger": "auto", "preTokens": 9, "postTokens": 1, "durationMs": 5})
        self.read(compact)
        self.assertEqual(moment(self.store, "PreCompact", "", None)["happened"], 1)

    def test_moments_the_logs_do_not_count_say_so_rather_than_zero(self):
        self.read(hook_ran("h1", "SessionStart:startup", "x1", 700))
        got = moment(self.store, "SessionStart", "startup", None)
        self.assertIsNone(got["happened"])
        self.assertEqual(got["wait"]["moments"], 1, "a recorded run still says how long it took")

    def test_tool_calls_older_than_the_window_are_not_kept(self):
        self.read(call("t1", "Bash", days=40), call("t2", "Bash"))
        kept = self.store.one("SELECT COUNT(*) AS n FROM log_facts WHERE kind = 'tool_call'")["n"]
        self.assertEqual(kept, 1)


if __name__ == "__main__":
    unittest.main()
