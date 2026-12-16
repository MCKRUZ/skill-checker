"""What the Plugins page shows about each plugin, read from its own files: what it is, where it came from, and
everything it adds to Claude Code (skills, commands, agents, hooks, MCP servers). Reads a fake home only."""
import json
import tempfile
import unittest
from pathlib import Path

from skillcheck import claude_code, plugin_details
from skillcheck.runner import remove_tree
from test_claude_code_sources import FakeHome, skill, write_json


class PluginDetailsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-pdetails-"))
        self.addCleanup(remove_tree, self.tmp)
        self.fake = FakeHome(self.tmp)
        self.home = self.fake.home
        root = self.fake.plugin("rich", "3.1")
        skill(root / "skills" / "tidy-notes")
        (root / "skills" / "tidy-notes" / "SKILL.md").write_text(
            "---\nname: tidy-notes\ndescription: Tidies meeting notes into decisions and actions.\n---\nBody\n",
            encoding="utf-8")
        write_json(root / ".claude-plugin" / "plugin.json", {
            "name": "rich", "displayName": "Rich Plugin", "version": "3.1",
            "description": "Does many things.", "author": {"name": "Ada", "email": "a@example.com"},
            "homepage": "https://example.com/rich", "repository": {"type": "git", "url": "https://github.com/ada/rich"},
            "license": "MIT", "keywords": ["notes", "meetings"],
            "userConfig": {"tone": {"type": "string", "title": "Tone", "description": "How formal the notes are"}},
            "mcpServers": {"notes-db": {"command": "npx", "args": ["-y", "notes-db"]}}})
        (root / "commands").mkdir()
        (root / "commands" / "summarize.md").write_text("---\ndescription: Summarize the notes\n---\nDo it.\n",
                                                        encoding="utf-8")
        (root / "agents").mkdir()
        (root / "agents" / "scribe.md").write_text("---\nname: scribe\ndescription: Writes minutes\n---\nYou.\n",
                                                   encoding="utf-8")
        write_json(root / "hooks" / "hooks.json", {"hooks": {
            "SessionStart": [{"hooks": [{"type": "command", "command": "echo hi"}]}],
            "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "check"}]},
                           {"matcher": "Write|Edit", "hooks": [{"type": "command", "command": "check2"}]}]}})
        write_json(root / ".mcp.json", {"mcpServers": {"notes-search": {"type": "http", "url": "https://x/mcp"}}})
        installed = json.loads((self.home / ".claude" / "plugins" / "installed_plugins.json").read_text())
        installed["plugins"]["rich@m"] = [{"scope": "user", "installPath": str(root), "version": "3.1",
                                           "installedAt": "2026-01-02T03:04:05.000Z",
                                           "lastUpdated": "2026-11-30T10:00:00.000Z"}]
        write_json(self.home / ".claude" / "plugins" / "installed_plugins.json", installed)
        write_json(self.home / ".claude" / "plugins" / "marketplaces" / "m" / ".claude-plugin" / "marketplace.json",
                   {"name": "m", "plugins": [{"name": "rich", "category": "productivity",
                                              "description": "Store text"}]})

    def details(self, plugin_id: str) -> dict:
        plugin = next(p for p in claude_code.plugins(self.home) if p.id == plugin_id)
        return plugin_details.details(plugin, self.home)

    def test_a_plugin_says_what_it_is_and_where_it_came_from(self) -> None:
        d = self.details("rich@m")
        self.assertEqual(d["display_name"], "Rich Plugin")
        self.assertEqual(d["description"], "Does many things.", "its own description wins over the store's")
        self.assertEqual((d["version"], d["author"], d["license"]), ("3.1", "Ada", "MIT"))
        self.assertEqual(d["homepage"], "https://example.com/rich")
        self.assertEqual(d["repository"], "https://github.com/ada/rich")
        self.assertEqual(d["keywords"], ["notes", "meetings"])
        self.assertEqual(d["category"], "productivity")
        self.assertEqual((d["installed_at"], d["updated_at"]), ("2026-01-02T03:04:05.000Z", "2026-11-30T10:00:00.000Z"))
        self.assertEqual(d["settings"], [{"key": "tone", "title": "Tone", "description": "How formal the notes are"}])

    def test_a_plugin_lists_everything_it_adds(self) -> None:
        d = self.details("rich@m")
        self.assertEqual(d["skills"], [{"name": "tidy-notes",
                                        "description": "Tidies meeting notes into decisions and actions."}])
        self.assertEqual(d["commands"], [{"name": "summarize", "description": "Summarize the notes"}])
        self.assertEqual(d["agents"], [{"name": "scribe", "description": "Writes minutes"}])
        self.assertEqual(d["hooks"], [{"event": "SessionStart", "matchers": [], "count": 1},
                                      {"event": "PreToolUse", "matchers": ["Bash", "Write|Edit"], "count": 2}])
        self.assertEqual(sorted(s["name"] for s in d["servers"]), ["notes-db", "notes-search"])
        self.assertEqual(next(s for s in d["servers"] if s["name"] == "notes-db")["runs"], "npx -y notes-db")
        self.assertEqual(next(s for s in d["servers"] if s["name"] == "notes-search")["runs"], "https://x/mcp")
        self.assertFalse(d["mod"])
        self.assertGreater(d["context_tokens"], 0, "skill, command and agent descriptions are listed every session")

    def test_commands_and_agents_in_subfolders_count_and_are_named_as_claude_code_names_them(self) -> None:
        root = self.fake.plugins / "rich" / "3.1"
        (root / "commands" / "db").mkdir()
        (root / "commands" / "db" / "migrate.md").write_text("---\nname: ignored\n---\nMove the schema on.\n",
                                                            encoding="utf-8")
        (root / "agents" / "review").mkdir()
        (root / "agents" / "review" / "security.md").write_text("---\nname: security\ndescription: Checks\n---\n",
                                                               encoding="utf-8")
        (root / "agents" / "NOTES.md").write_text("Notes kept beside the agents, not an agent.\n", encoding="utf-8")
        d = self.details("rich@m")
        self.assertEqual(d["commands"], [{"name": "db:migrate", "description": "Move the schema on."},
                                         {"name": "summarize", "description": "Summarize the notes"}])
        self.assertEqual(d["agents"], [{"name": "review:security", "description": "Checks"},
                                       {"name": "scribe", "description": "Writes minutes"}])

    def test_a_bare_plugin_and_an_interface_mod_are_described_without_errors(self) -> None:
        d = self.details("off@m")
        self.assertEqual(d["display_name"], "off")
        self.assertEqual([d["commands"], d["agents"], d["hooks"], d["servers"], d["settings"]], [[]] * 5)
        root = self.fake.plugins / "off" / "1.0"
        write_json(root / "hooks" / "hooks.json", {"modules": ["./register.tsx"]})
        (root / ".claude-plugin").mkdir(exist_ok=True)
        (root / ".claude-plugin" / "plugin.json").write_text("{not json", encoding="utf-8")
        d = self.details("off@m")
        self.assertTrue(d["mod"], "a hooks file holding modules changes Claude's interface")
        self.assertEqual(d["hooks"], [])

    def test_a_synced_plugin_names_the_catalog_it_came_from(self) -> None:
        synced = self.home / ".claude" / "plugins" / "synced" / "acct"
        write_json(synced / "uuid-1.meta.json", {"marketplace_name": "anthropic-plugin-directory"})
        d = self.details("design@synced")
        self.assertEqual(d["source"], "anthropic-plugin-directory")


if __name__ == "__main__":
    unittest.main()
