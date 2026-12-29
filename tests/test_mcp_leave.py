"""Leaving a project's own copy of a tool (MCP) server undecided on purpose: skillcheck remembers the choice so it
stops asking, writes nothing Claude Code reads, and asks again once that copy changes. A fake home, never the real
one."""
import json
import tempfile
import unittest
from pathlib import Path

from skillcheck.runner import remove_tree
from skillcheck.service.api import Service
from skillcheck.service.protocol import ApiError, Channel

from test_mcp_about import Sink
from test_mcp_servers import ServerHome


class LeaveTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(remove_tree, self.tmp)
        self.h = ServerHome(self.tmp)
        self.service = Service(Channel(Sink()), home=self.tmp / "app-home", makers=[], claude_home=self.h.home)
        self.addCleanup(self.service.store.close)
        self.call = self.service.handlers()

    def server(self, name: str, scope: str = "project") -> dict:
        return next(s for s in self.call["servers.list"]({})["servers"] if s["name"] == name and s["scope"] == scope)

    def leave(self, name: str, left: bool = True) -> None:
        self.call["servers.leave"]({"key": self.server(name)["key"], "left": left})

    def claude_files(self) -> dict[str, bytes]:
        roots = (self.h.home, self.h.a, self.h.b)
        return {str(f): f.read_bytes() for r in roots for f in r.rglob("*.json")}

    def test_leaving_a_copy_marks_that_copy_only(self) -> None:
        self.assertFalse(self.server("projPending")["left"])
        self.leave("projPending")
        left = [s["name"] for s in self.call["servers.list"]({})["servers"] if s["left"]]
        self.assertEqual(left, ["projPending"])

    def test_leaving_changes_nothing_claude_code_reads(self) -> None:
        before = self.claude_files()
        self.leave("projPending")
        self.assertEqual(self.claude_files(), before)
        self.assertEqual(self.server("projPending")["states"][str(self.h.a)], "pending", "still undecided there")

    def test_asking_again_clears_the_mark(self) -> None:
        self.leave("projPending")
        self.leave("projPending", left=False)
        self.assertFalse(self.server("projPending")["left"])

    def test_the_mark_clears_when_the_projects_copy_changes(self) -> None:
        self.leave("projPending")
        file = self.h.a / ".mcp.json"
        data = json.loads(file.read_text(encoding="utf-8"))
        data["mcpServers"]["projPending"]["command"] = "something-else"
        file.write_text(json.dumps(data), encoding="utf-8")
        self.assertFalse(self.server("projPending")["left"], "he said yes to leaving the old command, not this one")

    def test_only_a_copy_waiting_for_approval_can_be_left(self) -> None:
        for name, scope in (("projApproved", "project"), ("userB", "user")):
            with self.assertRaises(ApiError):
                self.call["servers.leave"]({"key": self.server(name, scope)["key"], "left": True})
        with self.assertRaises(ApiError):
            self.call["servers.leave"]({"key": "project|nowhere||gone", "left": True})
        with self.assertRaises(ApiError):
            self.call["servers.leave"]({"key": self.server("projPending")["key"], "left": "yes"})


if __name__ == "__main__":
    unittest.main()
