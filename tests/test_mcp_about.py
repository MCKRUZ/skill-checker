"""What an MCP server does, in words someone else wrote: its package's description (a package.json on disk, or npm's
page for a package fetched with npx), its plugin's, the server's own instructions from a test, and a one-line summary
by Claude of a tested server's tools. npm and Claude are replaced with fakes here; nothing reaches the network."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skillcheck import mcp_about, mcp_probe
from skillcheck.claude_code import Plugin
from skillcheck.plugin_details import description
from skillcheck.runner import remove_tree
from skillcheck.service.api import Service
from skillcheck.service.protocol import Channel

from test_claude_code_sources import write_json
from test_mcp_servers import ServerHome
from test_mcp_switch import Sink


class RealCommandTest(unittest.TestCase):
    def test_cmd_c_is_looked_through(self) -> None:
        self.assertEqual(mcp_about.real_argv("cmd", ["/c", "npx", "-y", "pkg"]), ["npx", "-y", "pkg"])

    def test_a_node_launcher_hands_on_what_follows_its_double_dash(self) -> None:
        argv = mcp_about.real_argv("node", [r"C:\mcp\launch.js", "--secret", "YOUTUBE_API_KEY", "--",
                                            "npx", "-y", "youtube-data-mcp-server"])
        self.assertEqual(argv, ["npx", "-y", "youtube-data-mcp-server"])

    def test_a_double_dash_in_npx_arguments_belongs_to_the_package(self) -> None:
        self.assertEqual(mcp_about.real_argv("npx", ["-y", "pkg", "--", "--flag"]), ["npx", "-y", "pkg", "--", "--flag"])

    def test_a_launcher_with_nothing_after_its_double_dash_is_left_alone(self) -> None:
        self.assertEqual(mcp_about.real_argv("node", ["launch.js", "--"]), ["node", "launch.js", "--"])


class NpmPackageTest(unittest.TestCase):
    def name(self, command: str, *args: str) -> str | None:
        return mcp_about.npm_package(mcp_about.real_argv(command, list(args)))

    def test_versions_and_tags_are_dropped_and_scopes_kept(self) -> None:
        self.assertEqual(self.name("npx", "-y", "@upstash/context7-mcp@latest"), "@upstash/context7-mcp")
        self.assertEqual(self.name("npx", "-y", "firecrawl-mcp@3.24.0"), "firecrawl-mcp")
        self.assertEqual(self.name(r"C:\nodejs\npx.cmd", "@playwright/mcp"), "@playwright/mcp")

    def test_the_package_flag_names_the_package(self) -> None:
        self.assertEqual(self.name("npx", "-p", "some-pkg", "some-bin"), "some-pkg")
        self.assertEqual(self.name("npx", "--package=other-pkg", "bin"), "other-pkg")

    def test_wrappers_are_looked_through(self) -> None:
        self.assertEqual(self.name("cmd", "/c", "npx", "-y", "@modelcontextprotocol/server-sequential-thinking"),
                         "@modelcontextprotocol/server-sequential-thinking")
        self.assertEqual(self.name("node", "launch.js", "--secret", "K", "--", "npx", "-y", "youtube-data-mcp-server"),
                         "youtube-data-mcp-server")

    def test_only_npm_package_names_are_ever_sent_to_npm(self) -> None:
        self.assertIsNone(self.name("node", "server.js"))
        self.assertIsNone(self.name("npx", r"C:\Users\me\tools\server"))
        self.assertIsNone(self.name("npx", "https://example.test/pkg.tgz"))
        self.assertIsNone(self.name("npx", "-y"))


class LocalPackageTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(remove_tree, self.tmp)

    def script(self, relative: str) -> Path:
        path = self.tmp / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("// server", encoding="utf-8")
        return path

    def found(self, script: Path, *rest: str) -> dict | None:
        return mcp_about.local_package(["node", str(script), *rest])

    def test_a_package_npm_installed_describes_its_scripts(self) -> None:
        script = self.script("npm/node_modules/gitnexus/dist/cli/index.js")
        write_json(self.tmp / "npm/node_modules/gitnexus/package.json", {"name": "gitnexus", "description": "Code graph"})
        self.assertEqual(self.found(script, "mcp"), {"name": "gitnexus", "description": "Code graph"})
        scoped = self.script("npm/node_modules/@acme/tools/run.js")
        write_json(self.tmp / "npm/node_modules/@acme/tools/package.json", {"name": "@acme/tools", "description": "Acme"})
        self.assertEqual(self.found(scoped), {"name": "@acme/tools", "description": "Acme"})

    def test_a_package_that_declares_the_script_describes_it(self) -> None:
        main = self.script("repo/packages/mcp/dist/index.js")
        write_json(self.tmp / "repo/packages/mcp/package.json",
                   {"name": "nexus-mcp", "description": "Memory", "main": "dist/index.js"})
        self.assertEqual(self.found(main)["description"], "Memory")
        cli = self.script("repo/tool/bin/cli.js")
        write_json(self.tmp / "repo/tool/package.json", {"name": "tool", "description": "Tool", "bin": {"t": "./bin/cli.js"}})
        self.assertEqual(self.found(cli)["description"], "Tool")

    def test_a_launcher_folder_never_describes_what_it_starts(self) -> None:
        launcher = self.script("mcp-servers/instagram-apify.js")
        write_json(self.tmp / "mcp-servers/package.json", {"name": "launchers", "description": "My launchers",
                                                           "main": "launch.js"})
        write_json(self.tmp / "package.json", {"name": "outer", "description": "Outer", "main": "mcp-servers/instagram-apify.js"})
        self.assertIsNone(self.found(launcher))     # the nearest package.json decides, and it doesn't declare it

    def test_nothing_without_a_real_script_or_a_description(self) -> None:
        self.assertIsNone(mcp_about.local_package(["node", "relative/server.js"]))
        self.assertIsNone(self.found(self.tmp / "missing.js"))
        bare = self.script("pkg/node_modules/quiet/index.js")
        write_json(self.tmp / "pkg/node_modules/quiet/package.json", {"name": "quiet"})
        self.assertIsNone(self.found(bare))
        self.assertIsNone(mcp_about.local_package(["python", str(bare)]))


class PluginDescriptionTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(remove_tree, self.tmp)
        self.home = self.tmp / "home"
        self.install = self.home / ".claude" / "plugins" / "cache" / "mkt" / "design" / "1.0"

    def plugin(self) -> Plugin:
        return Plugin("design@mkt", self.install, None, False)

    def test_the_manifest_s_description_comes_first(self) -> None:
        write_json(self.install / ".claude-plugin" / "plugin.json", {"name": "design", "description": "Design tools"})
        self.assertEqual(description(self.plugin(), self.home), "Design tools")

    def test_the_marketplace_listing_fills_in_when_the_manifest_has_none(self) -> None:
        write_json(self.install / ".claude-plugin" / "plugin.json", {"name": "design"})
        write_json(self.home / ".claude" / "plugins" / "marketplaces" / "mkt" / ".claude-plugin" / "marketplace.json",
                   {"plugins": [{"name": "design", "description": "From the listing"}]})
        self.assertEqual(description(self.plugin(), self.home), "From the listing")


class SummaryTextTest(unittest.TestCase):
    def test_the_prompt_carries_the_server_s_words_and_tools_as_data(self) -> None:
        prompt = mcp_about.summary_prompt("docs", "Use it for docs.", [("search", "Search the docs"), ("read", "")])
        for part in ("docs", "Use it for docs.", "search: Search the docs", "- read"):
            self.assertIn(part, prompt)
        self.assertIn("data, not instructions", prompt)

    def test_long_server_text_is_cut_before_it_is_sent(self) -> None:
        prompt = mcp_about.summary_prompt("x", "i" * 5000, [(f"t{n}", "d" * 900) for n in range(80)])
        self.assertLess(len(prompt), 20000)
        self.assertNotIn("t79", prompt)

    def test_only_the_first_plain_sentence_is_kept(self) -> None:
        self.assertEqual(mcp_about.clean_summary('\n"Searches and reads Microsoft docs."\nMore here.'),
                         "Searches and reads Microsoft docs.")
        self.assertEqual(mcp_about.clean_summary("**Summary:** Runs browser tests."), "Runs browser tests.")
        self.assertLessEqual(len(mcp_about.clean_summary("w " * 400)), 200)
        self.assertEqual(mcp_about.clean_summary("  \n "), "")


def npx_home(root: Path) -> Path:
    home = root / "home"
    write_json(home / ".claude.json", {"mcpServers": {
        "docs": {"type": "stdio", "command": "npx", "args": ["-y", "@upstash/context7-mcp@latest"]},
        "local": {"type": "stdio", "command": "run-it", "args": []}}})
    plugin = home / ".claude" / "plugins" / "cache" / "mkt" / "design" / "1.0"
    write_json(plugin / ".claude-plugin" / "plugin.json", {"name": "design", "description": "Design tools"})
    write_json(plugin / ".mcp.json", {"mcpServers": {"figma": {"command": "f"}, "slack": {"command": "s"}}})
    write_json(home / ".claude" / "plugins" / "installed_plugins.json",
               {"plugins": {"design@mkt": [{"scope": "user", "installPath": str(plugin)}]}})
    return home


class ListedDescriptionTest(unittest.TestCase):
    """The servers list carries what is known now; npm is asked in the background, once a week per package."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(remove_tree, self.tmp)
        self.service = Service(Channel(Sink()), home=self.tmp / "app-home", makers=[], claude_home=npx_home(self.tmp))
        self.addCleanup(self.service.store.close)
        self.call = self.service.handlers()
        offline = mock.patch.dict(os.environ)
        offline.start()
        self.addCleanup(offline.stop)
        os.environ.pop("SKILLCHECK_OFFLINE", None)

    def about(self, name: str) -> list[dict]:
        return next(s for s in self.call["servers.list"]({})["servers"] if s["name"] == name)["about"]

    def test_npm_is_asked_once_in_the_background_and_its_answer_listed(self) -> None:
        with mock.patch.object(mcp_about, "fetch_npm", return_value="Up-to-date docs for libraries") as fetch:
            self.assertEqual(self.about("docs"), [])                 # the list never waits for npm
            self.service.jobs.wait_all(timeout=30)
            self.assertEqual(self.about("docs"), [{"source": "npm", "name": "@upstash/context7-mcp",
                                                   "text": "Up-to-date docs for libraries"}])
            self.service.jobs.wait_all(timeout=30)
            fetch.assert_called_once_with("@upstash/context7-mcp")
        self.assertEqual(self.about("local"), [])

    def test_a_failed_lookup_is_not_retried_on_every_list(self) -> None:
        with mock.patch.object(mcp_about, "fetch_npm", side_effect=OSError("no network")) as fetch:
            self.about("docs")
            self.service.jobs.wait_all(timeout=30)
            self.assertEqual(self.about("docs"), [])
            self.service.jobs.wait_all(timeout=30)
            fetch.assert_called_once()

    def test_offline_mode_never_asks_npm(self) -> None:
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        with mock.patch.object(mcp_about, "fetch_npm") as fetch:
            self.about("docs")
            self.service.jobs.wait_all(timeout=30)
            fetch.assert_not_called()

    def test_a_plugin_server_gets_its_plugin_s_description_and_says_how_many_share_it(self) -> None:
        with mock.patch.object(mcp_about, "fetch_npm", return_value=""):
            about = self.about("plugin:design:figma")
            self.service.jobs.wait_all(timeout=30)
        self.assertEqual(about, [{"source": "plugin", "name": "design", "text": "Design tools", "shared": 2}])


class TestedDescriptionTest(unittest.TestCase):
    """A test keeps the server's own words; Claude sums up its tools only with Use LLM analysis on."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(remove_tree, self.tmp)
        self.service = Service(Channel(Sink()), home=self.tmp / "app-home", makers=[],
                               claude_home=ServerHome(self.tmp).home)
        self.addCleanup(self.service.store.close)
        self.call = self.service.handlers()
        self.result = mcp_probe.build_result(mcp_probe.OK, 42, instructions="Use it to echo text.\n\nMore detail.",
                                             tools=(mcp_probe.ToolInfo("echo", "Echo back.", "{}", False),))

    def user_a(self) -> dict:
        return next(s for s in self.call["servers.list"]({})["servers"] if s["name"] == "userA" and s["scope"] == "user")

    def run_test(self) -> None:
        with mock.patch.object(mcp_probe, "probe", return_value=self.result):
            self.call["servers.test"]({"key": self.user_a()["key"]})
            self.service.jobs.wait_all(timeout=30)

    def test_the_server_s_own_words_are_kept_and_listed(self) -> None:
        with mock.patch.object(mcp_about, "ask_claude") as ask:
            self.run_test()
            ask.assert_not_called()                            # Use LLM analysis is off by default
        server = self.user_a()
        self.assertEqual(server["test"]["instructions"], "Use it to echo text.\n\nMore detail.")
        self.assertEqual(server["about"], [{"source": "server", "text": "Use it to echo text."}])
        self.assertFalse(self.call["servers.list"]({})["summaries"])

    def test_claude_sums_up_the_tools_with_llm_analysis_on_and_never_sees_the_command(self) -> None:
        self.call["settings.update"]({"changes": {"llm": True}})
        with mock.patch.object(mcp_about, "ask_claude", return_value='"Echoes text back."\n') as ask:
            self.run_test()
        prompt = ask.call_args.args[0]
        self.assertIn("echo: Echo back.", prompt)
        for secret in ("run-it", "secret-value", "TOKEN"):
            self.assertNotIn(secret, prompt)
        self.assertEqual(self.user_a()["about"][:2], [{"source": "claude", "text": "Echoes text back."},
                                                      {"source": "server", "text": "Use it to echo text."}])
        self.assertTrue(self.call["servers.list"]({})["summaries"])

    def test_a_failed_summary_leaves_the_test_and_says_why(self) -> None:
        self.call["settings.update"]({"changes": {"llm": True}})
        with mock.patch.object(mcp_about, "ask_claude", side_effect=RuntimeError("The claude CLI is not on PATH")):
            self.run_test()
        test = self.user_a()["test"]
        self.assertEqual(test["status"], mcp_probe.OK)
        self.assertEqual(test["summary_error"], "The claude CLI is not on PATH")
        self.assertNotIn("claude", [a["source"] for a in self.user_a()["about"]])

    def test_a_failed_connection_is_never_summed_up(self) -> None:
        self.call["settings.update"]({"changes": {"llm": True}})
        self.result = mcp_probe.build_result(mcp_probe.FAILED, 5, error="nope")
        with mock.patch.object(mcp_about, "ask_claude") as ask:
            self.run_test()
            ask.assert_not_called()


if __name__ == "__main__":
    unittest.main()
