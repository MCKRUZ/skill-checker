"""Every tool (MCP) server Claude Code can start, and whether it starts in each project. The expected states come
from Claude Code 2.1.329 itself: `claude mcp get` run against a throwaway home with these same files printed
"Disabled for this project", "Pending approval", "Rejected" or tried to connect. The scan reads a fake home,
never the real ~/.claude.json."""
import tempfile
import unittest
from pathlib import Path

from skillcheck import mcp_servers as m
from skillcheck.claude_code import project_key, project_label
from skillcheck.runner import remove_tree

from test_claude_code_sources import write_json


def stdio(command: str = "run-it", **extra) -> dict:
    return {"type": "stdio", "command": command, "args": [], **extra}


class ServerHome:
    """A home with servers at every scope, two projects, and every on/off and approval list."""

    def __init__(self, root: Path) -> None:
        self.home = root / "home"
        self.a = root / "repos" / "a"
        self.b = root / "repos" / "b"
        self.a.mkdir(parents=True)
        self.b.mkdir(parents=True)
        claude = self.home / ".claude"
        write_json(self.home / ".claude.json", {
            "mcpServers": {"userA": stdio(env={"TOKEN": "secret-value"}), "userB": stdio(),
                           "both": stdio("user-copy")},
            "projects": {
                self.a.as_posix(): {
                    "hasTrustDialogAccepted": True,
                    "disabledMcpServers": ["userA", "projOff", "plugin:tools:srv"],
                    "mcpServers": {"localC": stdio(), "both": stdio("local-copy")},
                    "enabledMcpjsonServers": ["projOldApproved"],      # older Claude Code kept approvals here
                    "disabledMcpjsonServers": ["projOldRejected"],
                },
                str(self.a): {"disabledMcpServers": ["userB"]},        # the same project, other slashes
                self.b.as_posix(): {"hasTrustDialogAccepted": True},
            }})
        write_json(self.a / ".mcp.json", {"mcpServers": {
            "projOff": stdio(), "projApproved": stdio(), "projPending": stdio(), "projRejected": stdio(),
            "projOldApproved": stdio(), "projOldRejected": stdio(), "both": stdio("project-copy"),
            "web": {"type": "http", "url": "https://example.test/mcp", "headers": {"Authorization": "Bearer x"}}}})
        write_json(self.a / ".claude" / "settings.local.json", {
            "enabledMcpjsonServers": ["projApproved", "projOff", "projRejected", "both", "web"],
            "disabledMcpjsonServers": ["projRejected"]})
        write_json(self.b / ".mcp.json", {"mcpServers": {"bOnly": stdio()}})
        write_json(self.b / ".claude" / "settings.json", {"enableAllProjectMcpServers": True})
        plugin = claude / "plugins" / "cache" / "mkt" / "tools" / "1.0"
        write_json(plugin / ".claude-plugin" / "plugin.json", {"name": "tools"})
        write_json(plugin / ".mcp.json", {"mcpServers": {"srv": stdio("plugin-cmd")}})
        write_json(claude / "plugins" / "installed_plugins.json",
                   {"plugins": {"tools@mkt": [{"scope": "user", "installPath": str(plugin)}]}})
        write_json(claude / "settings.json", {"enabledPlugins": {"tools@mkt": True}})


class InventoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.h = ServerHome(self.tmp)
        self.inv = m.inventory(self.h.home)

    def tearDown(self) -> None:
        remove_tree(self.tmp)

    def server(self, name: str, scope: str) -> m.Server:
        return next(s for s in self.inv.servers if s.name == name and s.scope == scope)

    def state(self, name: str, scope: str, project: Path) -> str | None:
        return self.inv.state(self.server(name, scope), project)

    def test_a_server_list_that_is_not_a_list_of_servers_is_left_out_not_fatal(self) -> None:
        home, repo = self.tmp / "broken-home", self.tmp / "broken-repo"
        repo.mkdir()
        write_json(home / ".claude.json", {"mcpServers": ["userA"], "projects": {
            repo.as_posix(): {"hasTrustDialogAccepted": True, "mcpServers": "localC"}}})
        write_json(repo / ".mcp.json", {"mcpServers": [{"name": "projA"}]})
        self.assertEqual([s.name for s in m.inventory(home).servers], [])

    def test_every_scope_is_found_and_named_as_claude_code_names_it(self) -> None:
        names = {(s.scope, s.name) for s in self.inv.servers}
        self.assertIn(("user", "userA"), names)
        self.assertIn(("local", "localC"), names)
        self.assertIn(("project", "projPending"), names)
        self.assertIn(("plugin", "plugin:tools:srv"), names)

    def test_one_name_at_three_scopes_is_three_servers_and_the_most_specific_wins(self) -> None:
        both = [s for s in self.inv.servers if s.name == "both"]
        self.assertEqual({s.scope for s in both}, {"user", "local", "project"})
        self.assertEqual(len({s.key for s in both}), 3)
        self.assertEqual(self.state("both", "local", self.h.a), m.ON)
        self.assertEqual(self.state("both", "project", self.h.a), m.SHADOWED)
        self.assertEqual(self.state("both", "user", self.h.a), m.SHADOWED)
        self.assertEqual(self.state("both", "user", self.h.b), m.ON)

    def test_the_project_off_list_turns_off_servers_of_every_scope(self) -> None:
        self.assertEqual(self.state("userA", "user", self.h.a), m.OFF)
        self.assertEqual(self.state("userA", "user", self.h.b), m.ON)
        self.assertEqual(self.state("projOff", "project", self.h.a), m.OFF)
        self.assertEqual(self.state("plugin:tools:srv", "plugin", self.h.a), m.OFF)
        self.assertEqual(self.state("plugin:tools:srv", "plugin", self.h.b), m.ON)

    def test_entries_for_one_project_under_two_spellings_count_together(self) -> None:
        self.assertEqual(self.state("userB", "user", self.h.a), m.OFF)

    def test_shared_servers_wait_for_approval_and_a_reject_anywhere_wins(self) -> None:
        self.assertEqual(self.state("projApproved", "project", self.h.a), m.ON)
        self.assertEqual(self.state("projPending", "project", self.h.a), m.PENDING)
        self.assertEqual(self.state("projRejected", "project", self.h.a), m.REJECTED)
        self.assertEqual(self.state("projOldApproved", "project", self.h.a), m.ON)
        self.assertEqual(self.state("projOldRejected", "project", self.h.a), m.REJECTED)
        self.assertEqual(self.state("bOnly", "project", self.h.b), m.ON)   # enableAllProjectMcpServers

    def test_approvals_in_shared_project_settings_count_only_once_the_folder_is_trusted(self) -> None:
        write_json(self.h.home / ".claude.json", {"projects": {self.h.b.as_posix(): {}}})
        inv = m.inventory(self.h.home)
        srv = next(s for s in inv.servers if s.name == "bOnly")
        self.assertEqual(inv.state(srv, self.h.b), m.PENDING)

    def test_a_server_only_loads_in_its_own_project(self) -> None:
        self.assertIsNone(self.state("localC", "local", self.h.b))
        self.assertIsNone(self.state("projPending", "project", self.h.b))
        self.assertEqual(self.state("localC", "local", self.h.a), m.ON)

    def test_a_server_from_a_plugin_that_is_off_does_not_load(self) -> None:
        write_json(self.h.b / ".claude" / "settings.local.json", {"enabledPlugins": {"tools@mkt": False}})
        inv = m.inventory(self.h.home)
        srv = next(s for s in inv.servers if s.scope == "plugin")
        self.assertEqual(inv.state(srv, self.h.b), m.PLUGIN_OFF)

    def test_secret_values_never_leave_the_engine(self) -> None:
        a = self.server("userA", "user").public()
        web = self.server("web", "project").public()
        self.assertEqual(a["env_names"], ["TOKEN"])
        self.assertEqual(web["header_names"], ["Authorization"])
        self.assertNotIn("secret-value", repr(a))
        self.assertNotIn("Bearer x", repr(web))
        self.assertEqual(web["transport"], "http")
        self.assertEqual(web["url"], "https://example.test/mcp")

    def test_the_off_list_entry_is_written_under_the_key_claude_code_uses(self) -> None:
        self.assertEqual(self.inv.project_entry_key(self.h.a), self.h.a.as_posix())
        fresh = self.tmp / "repos" / "new"
        fresh.mkdir()
        self.assertEqual(self.inv.project_entry_key(fresh), fresh.resolve().as_posix())

    def test_a_missing_or_broken_config_reads_as_no_servers(self) -> None:
        (self.h.home / ".claude.json").write_text("{not json", encoding="utf-8")
        inv = m.inventory(self.h.home)
        self.assertFalse([s for s in inv.servers if s.scope in ("user", "local")])
        self.assertNotIn(project_key(self.h.a), {project_key(p) for p in inv.projects})




class UnapprovedProjectCopyTest(unittest.TestCase):
    """A name defined as yours and in a project's .mcp.json. Claude Code 2.1.329 (`claude mcp get` and `claude mcp
    list` against a throwaway home, 2026-12-15) used the project's copy only once approved; while it waited for
    approval, or after a reject, it used yours."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(remove_tree, self.tmp)
        home, self.p = self.tmp / "home", self.tmp / "proj"
        self.p.mkdir()
        names = ("dupPending", "dupApproved", "dupRejected")
        write_json(home / ".claude.json", {"mcpServers": {n: stdio("user-copy") for n in names},
                                           "projects": {self.p.as_posix(): {"hasTrustDialogAccepted": True}}})
        write_json(self.p / ".mcp.json", {"mcpServers": {n: stdio("project-copy") for n in names}})
        write_json(self.p / ".claude" / "settings.local.json",
                   {"enabledMcpjsonServers": ["dupApproved"], "disabledMcpjsonServers": ["dupRejected"]})
        self.inv = m.inventory(home)

    def state(self, name: str, scope: str) -> str | None:
        srv = next(s for s in self.inv.servers if s.name == name and s.scope == scope)
        return self.inv.state(srv, self.p)

    def test_yours_runs_while_the_project_copy_waits_for_approval(self) -> None:
        self.assertEqual(self.state("dupPending", "user"), m.ON)
        self.assertEqual(self.state("dupPending", "project"), m.PENDING)

    def test_yours_runs_when_the_project_copy_is_rejected(self) -> None:
        self.assertEqual(self.state("dupRejected", "user"), m.ON)
        self.assertEqual(self.state("dupRejected", "project"), m.REJECTED)

    def test_an_approved_project_copy_replaces_yours(self) -> None:
        self.assertEqual(self.state("dupApproved", "project"), m.ON)
        self.assertEqual(self.state("dupApproved", "user"), m.SHADOWED)


class ProjectLabelTest(unittest.TestCase):
    def test_a_project_is_shown_by_its_folder_name(self) -> None:
        self.assertEqual(project_label(Path("C:/code/alpha")), "alpha")

    def test_a_drive_root_project_is_shown_by_its_path_never_a_blank(self) -> None:
        root = Path(Path.cwd().anchor)
        self.assertEqual(project_label(root), str(root))
        self.assertTrue(project_label(root).strip())


if __name__ == "__main__":
    unittest.main()
