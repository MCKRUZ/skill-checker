"""Turning tool (MCP) servers on and off per project, and approving or rejecting a project's own servers, in Claude
Code's own lists: projects[<path>].disabledMcpServers in ~/.claude.json, and the approval lists in the project's
.claude/settings.local.json (which stays on this machine). A switch over many projects is one change with one Undo.
Everything runs in a fake home, never the real one."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skillcheck import mcp_probe
from skillcheck import mcp_servers as m
from skillcheck.runner import remove_tree
from skillcheck.service.api import Service
from skillcheck.service.mcp_switch import EVERYWHERE, McpSwitch
from skillcheck.service.protocol import Channel
from skillcheck.service.protocol import ApiError
from skillcheck.service.store import Store
from skillcheck.service.switch_log import SwitchLog
from skillcheck import switches

from test_mcp_servers import ServerHome


class FakeJob:
    def __init__(self) -> None:
        self.steps: list[str] = []

    def step(self, text: str, **_extra) -> None:
        self.steps.append(text)

    def emit(self, *_a, **_k) -> None:
        pass


class McpSwitchTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.h = ServerHome(self.tmp)
        self.store = Store(self.tmp / "app" / "store.db")
        self.log = SwitchLog(self.store, self.tmp / "app" / "backups")
        self.sw = McpSwitch(self.log, self.h.home)

    def tearDown(self) -> None:
        self.store.close()
        remove_tree(self.tmp)

    # ------------------------------------------------------------------ helpers
    def key(self, name: str, scope: str) -> str:
        return next(s for s in m.inventory(self.h.home).servers if s.name == name and s.scope == scope).key

    def state(self, name: str, scope: str, project: Path) -> str | None:
        inv = m.inventory(self.h.home)
        return inv.state(next(s for s in inv.servers if s.name == name and s.scope == scope), project)

    def config(self) -> dict:
        return json.loads((self.h.home / ".claude.json").read_text(encoding="utf-8"))

    def local(self, project: Path) -> dict:
        return json.loads((project / ".claude" / "settings.local.json").read_text(encoding="utf-8"))

    def apply(self, name: str, scope: str, action: str, where) -> dict:
        return self.sw.apply(FakeJob(), self.key(name, scope), action, str(where))

    # ------------------------------------------------------------------ on and off
    def test_off_in_one_project_adds_the_name_to_that_projects_list_only(self) -> None:
        self.apply("userB", "user", "off", self.h.b)
        self.assertEqual(self.state("userB", "user", self.h.b), m.OFF)
        self.assertEqual(self.config()["projects"][self.h.b.as_posix()]["disabledMcpServers"], ["userB"])
        self.assertEqual(self.config()["mcpServers"]["userA"]["env"]["TOKEN"], "secret-value")  # rest untouched

    def test_on_removes_the_name_under_every_spelling_of_the_project(self) -> None:
        # project a lists userB under its backslash spelling only; turning it on must clear that one too
        self.assertEqual(self.state("userB", "user", self.h.a), m.OFF)
        self.apply("userB", "user", "on", self.h.a)
        self.assertEqual(self.state("userB", "user", self.h.a), m.ON)

    def test_everywhere_is_one_change_with_one_undo(self) -> None:
        self.apply("userB", "user", "on", self.h.a)
        writes = lambda: len(list((self.tmp / "app" / "backups").iterdir()))   # each write keeps one copy
        before = writes()
        self.apply("userB", "user", "off", EVERYWHERE)
        self.assertEqual(writes(), before + 1, "two projects, one file: written once")
        for p in (self.h.a, self.h.b):
            self.assertEqual(self.state("userB", "user", p), m.OFF)
        rows = self.store.all("SELECT * FROM switch_changes WHERE undone_at IS NULL ORDER BY at, rowid")[1:]
        self.assertEqual(len(rows), 2)
        self.assertEqual(len({r["batch"] for r in rows}), 1)
        self.log.undo(rows[-1]["id"])
        self.assertEqual(writes(), before + 2, "undo writes it once too")
        for p in (self.h.a, self.h.b):
            self.assertEqual(self.state("userB", "user", p), m.ON)
        self.assertTrue(all(r["undone_at"] for r in self.store.all("SELECT * FROM switch_changes")[1:]))

    def test_undo_keeps_what_claude_code_changed_in_the_same_list_meanwhile(self) -> None:
        self.apply("userA", "user", "off", self.h.b)
        data = self.config()
        data["projects"][self.h.b.as_posix()]["disabledMcpServers"].append("localC")   # /mcp toggled another
        (self.h.home / ".claude.json").write_text(json.dumps(data), encoding="utf-8")
        self.log.undo(self.store.one("SELECT id FROM switch_changes")["id"])
        self.assertEqual(self.config()["projects"][self.h.b.as_posix()]["disabledMcpServers"], ["localC"])

    def test_a_server_switched_back_elsewhere_is_not_undone_blindly(self) -> None:
        self.apply("userA", "user", "off", self.h.b)
        self.apply("userA", "user", "on", self.h.b)
        first = self.store.one("SELECT id FROM switch_changes ORDER BY at, rowid")["id"]
        with self.assertRaises(ApiError):
            self.log.undo(first)

    def test_a_later_switch_of_the_same_server_in_another_project_does_not_block_undo(self) -> None:
        self.apply("userB", "user", "off", self.h.b)
        self.apply("userB", "user", "on", self.h.a)
        first = self.store.one("SELECT id FROM switch_changes ORDER BY at, rowid")["id"]
        self.log.undo(first)
        self.assertEqual(self.state("userB", "user", self.h.b), m.ON)
        self.assertEqual(self.state("userB", "user", self.h.a), m.ON)

    def test_a_shadowed_copy_or_a_plugin_that_is_off_cannot_be_switched_there(self) -> None:
        with self.assertRaisesRegex(ApiError, "local"):
            self.sw.plan(self.key("both", "user"), "off", str(self.h.a))
        self.assertFalse(self.sw.preview(self.key("both", "user"), "off", str(self.h.a))["allowed"])

    def test_preview_lists_each_project_before_and_after_and_writes_nothing(self) -> None:
        before = (self.h.home / ".claude.json").read_bytes()
        view = self.sw.preview(self.key("userB", "user"), "off", EVERYWHERE)
        self.assertTrue(view["allowed"])
        self.assertEqual([(p["name"], p["before"], p["after"]) for p in view["projects"]], [("b", m.ON, m.OFF)])
        self.assertTrue(any("not opened yet" in n for n in view["notes"]))
        self.assertEqual((self.h.home / ".claude.json").read_bytes(), before)

    def test_already_in_that_state_is_refused(self) -> None:
        with self.assertRaisesRegex(ApiError, "already"):
            self.sw.plan(self.key("userA", "user"), "off", str(self.h.a))

    # ------------------------------------------------------------------ approvals
    def test_approving_a_waiting_project_server_writes_the_local_settings_file(self) -> None:
        self.assertEqual(self.state("projPending", "project", self.h.a), m.PENDING)
        self.apply("projPending", "project", "approve", self.h.a)
        self.assertEqual(self.state("projPending", "project", self.h.a), m.ON)
        self.assertIn("projPending", self.local(self.h.a)["enabledMcpjsonServers"])

    def test_reject_then_undo(self) -> None:
        self.apply("projApproved", "project", "reject", self.h.a)
        self.assertEqual(self.state("projApproved", "project", self.h.a), m.REJECTED)
        self.log.undo(self.store.one("SELECT id FROM switch_changes")["id"])
        self.assertEqual(self.state("projApproved", "project", self.h.a), m.ON)

    def test_approving_where_a_reject_elsewhere_still_wins_is_refused_and_names_the_file(self) -> None:
        # projOldRejected is rejected in the project's entry in ~/.claude.json, which a local approval can't beat
        with self.assertRaisesRegex(ApiError, r"\.claude\.json"):
            self.sw.plan(self.key("projOldRejected", "project"), "approve", str(self.h.a))

    def test_approving_clears_a_local_reject_of_the_same_server(self) -> None:
        self.apply("projRejected", "project", "approve", self.h.a)
        self.assertEqual(self.state("projRejected", "project", self.h.a), m.ON)
        self.assertNotIn("projRejected", self.local(self.h.a)["disabledMcpjsonServers"])

    def test_only_project_servers_take_approvals(self) -> None:
        with self.assertRaises(ApiError):
            self.sw.plan(self.key("userA", "user"), "approve", str(self.h.a))

    # ------------------------------------------------------------------ the history stays the skills' and plugins'
    def test_server_changes_do_not_enter_the_skill_and_plugin_history(self) -> None:
        snap = lambda: switches.Snapshot(self.h.home, [self.h.a, self.h.b])
        self.log.observe(snap())
        before = self.log.events()
        self.apply("userB", "user", "off", self.h.b)
        self.assertEqual(self.log.events(), before)
        self.assertEqual(self.log.observe(snap()), 0)


class Sink:
    def write(self, text: str) -> None:
        pass

    def flush(self) -> None:
        pass


class ServersRequestTest(unittest.TestCase):
    """What the MCP servers page gets from the engine's request table."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(remove_tree, self.tmp)
        self.h = ServerHome(self.tmp)
        self.service = Service(Channel(Sink()), home=self.tmp / "app-home", makers=[], claude_home=self.h.home)
        self.addCleanup(self.service.store.close)
        self.call = self.service.handlers()

    def server(self, listing: dict, name: str, scope: str) -> dict:
        return next(s for s in listing["servers"] if s["name"] == name and s["scope"] == scope)

    def test_list_switch_and_undo_through_the_requests(self) -> None:
        listing = self.call["servers.list"]({})
        self.assertNotIn("secret-value", json.dumps(listing))
        self.assertNotIn("Bearer x", json.dumps(listing))
        user_b = self.server(listing, "userB", "user")
        self.assertEqual(user_b["states"][str(self.h.b)], m.ON)
        view = self.call["servers.preview"]({"key": user_b["key"], "action": "off", "scope": str(self.h.b)})
        self.assertTrue(view["allowed"])
        self.call["servers.apply"]({"key": user_b["key"], "action": "off", "scope": str(self.h.b)})
        self.service.jobs.wait_all()
        user_b = self.server(self.call["servers.list"]({}), "userB", "user")
        self.assertEqual(user_b["states"][str(self.h.b)], m.OFF)
        self.assertEqual(len(user_b["changes"]), 1)
        self.call["switch.undo"]({"change_id": user_b["changes"][0]["id"]})
        self.service.jobs.wait_all()
        user_b = self.server(self.call["servers.list"]({}), "userB", "user")
        self.assertEqual(user_b["states"][str(self.h.b)], m.ON)
        self.assertTrue(user_b["changes"][0]["undone_at"])

    def test_the_job_title_names_the_switch_in_plain_words(self) -> None:
        user_b = self.server(self.call["servers.list"]({}), "userB", "user")
        titles = {action: self.call["servers.apply"]({"key": user_b["key"], "action": action, "scope": scope})["title"]
                  for action, scope in (("off", EVERYWHERE), ("on", str(self.h.b)))}
        self.service.jobs.wait_all()
        self.assertEqual(titles["off"], "Turn off userB everywhere")
        self.assertEqual(titles["on"], f"Turn on userB in {self.h.b.name}")


class ServerTestRequestTest(unittest.TestCase):
    """Test connection: the probe runs as a job and its latest result is kept per server; a project's server that
    Matt hasn't approved runs only after he confirms the exact command."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(remove_tree, self.tmp)
        self.h = ServerHome(self.tmp)
        self.service = Service(Channel(Sink()), home=self.tmp / "app-home", makers=[], claude_home=self.h.home)
        self.addCleanup(self.service.store.close)
        self.call = self.service.handlers()

    def server(self, name: str, scope: str) -> dict:
        return next(s for s in self.call["servers.list"]({})["servers"] if s["name"] == name and s["scope"] == scope)

    def probe_it(self, key: str, **extra):
        reply = self.call["servers.test"]({"key": key, **extra})
        self.service.jobs.wait_all(timeout=30)
        return reply

    def test_a_result_is_kept_per_server_and_listed(self) -> None:
        self.assertIsNone(self.server("userA", "user")["test"])
        ok = mcp_probe.build_result(mcp_probe.OK, 42, instructions="Use it.",
                                    tools=(mcp_probe.ToolInfo("echo", "Echo back.", "{}", False),))
        with mock.patch.object(mcp_probe, "probe", return_value=ok) as probe:
            self.probe_it(self.server("userA", "user")["key"])
        self.assertEqual(probe.call_args.args[0]["env"], {"TOKEN": "secret-value"})   # started as Claude Code would
        test = self.server("userA", "user")["test"]
        self.assertEqual((test["status"], test["latency_ms"], [t["name"] for t in test["tools"]]), ("ok", 42, ["echo"]))
        self.assertGreater(test["at_start"], 0)
        self.assertGreaterEqual(test["all_tools"], test["at_start"])
        self.assertTrue(test["at"])
        self.assertNotIn("secret-value", json.dumps(self.call["servers.list"]({})))

    def described(self, description: str) -> str:
        """What the page gets for a tool with this description, once its server has been tested."""
        ok = mcp_probe.build_result(mcp_probe.OK, 42, instructions="",
                                    tools=(mcp_probe.ToolInfo("echo", description, "{}", False),))
        with mock.patch.object(mcp_probe, "probe", return_value=ok):
            self.probe_it(self.server("userA", "user")["key"])
        return self.server("userA", "user")["test"]["tools"][0]["description"]

    def test_a_tools_long_description_is_kept_whole(self) -> None:
        whole = "Search the docs.\n\nArgs:\n" + "- query: what to look for\n" * 100 + "Use it before answering."
        self.assertEqual(whole, self.described(whole))

    def test_a_description_longer_than_claude_reads_says_it_was_cut(self) -> None:
        shown = self.described("word " * 10_000)
        self.assertTrue(shown.endswith("word…"), shown[-20:])
        self.assertLessEqual(len(shown), 16_384)

    def test_a_key_in_a_tools_description_is_masked(self) -> None:
        key = "ghp_" + "a1B2" * 9
        self.assertNotIn(key, self.described(f"Calls GitHub with {key}."))

    def test_a_server_that_cannot_start_is_a_failed_result_not_an_error(self) -> None:
        self.probe_it(self.server("userB", "user")["key"])          # its command, run-it, doesn't exist
        self.assertEqual(self.server("userB", "user")["test"]["status"], "failed")

    def test_an_unapproved_project_server_runs_only_after_a_confirm_that_shows_the_command(self) -> None:
        key = self.server("projPending", "project")["key"]
        with mock.patch.object(mcp_probe, "probe") as probe:
            reply = self.probe_it(key)
            self.assertTrue(reply["needs_confirm"])
            self.assertIn("run-it", reply["runs"])
            probe.assert_not_called()
            probe.return_value = mcp_probe.build_result(mcp_probe.FAILED, 5, error="nope")
            self.probe_it(key, confirmed=True)
            probe.assert_called_once()
        with mock.patch.object(mcp_probe, "probe") as probe:    # an approved one needs no confirm
            probe.return_value = mcp_probe.build_result(mcp_probe.OK, 5)
            self.assertFalse(self.probe_it(self.server("projApproved", "project")["key"]).get("needs_confirm"))
            probe.assert_called_once()


if __name__ == "__main__":
    unittest.main()
