"""Notes about a tool server's own config: secrets written in plain sight (a problem: anyone who reads the file
or a screenshot has them), packages that update themselves on every start, and plain-http remote servers (review
notes). The app also never shows a secret it spots: it is masked wherever the command or URL is displayed."""
import unittest
from pathlib import Path

from skillcheck import mcp_risks as r
from skillcheck.mcp_servers import Server, _frozen


def srv(**spec) -> Server:
    return Server("s", "user", _frozen(spec), Path("x"))


def codes(server: Server) -> list[str]:
    return [n["code"] for n in r.notes(server)]


class RiskNotesTest(unittest.TestCase):
    def test_a_key_in_the_arguments_is_a_problem_and_is_masked(self) -> None:
        s = srv(command="node", args=["server.js", "--api-key", "sk-ant-abcdef1234567890abcdef"])
        self.assertIn("secret_in_config", codes(s))
        self.assertEqual(r.notes(s)[0]["level"], r.PROBLEM)
        shown = r.masked(s.public())
        self.assertNotIn("abcdef1234567890", " ".join(shown["args"]))
        self.assertIn("--api-key", shown["args"])

    def test_a_token_in_the_url_is_a_problem_and_is_masked(self) -> None:
        s = srv(type="http", url="https://mcp.example.test/sse?token=ghp_abcdefghijklmnopqrstuvwxyz0123456789")
        self.assertIn("secret_in_config", codes(s))
        self.assertNotIn("ghp_abc", r.masked(s.public())["url"])

    def test_option_values_named_like_secrets_count_even_without_a_known_prefix(self) -> None:
        self.assertIn("secret_in_config", codes(srv(command="x", args=["--token=hunter2hunter2"])))
        self.assertIn("secret_in_config", codes(srv(command="x", args=["--password", "correct-horse"])))

    def test_a_value_that_names_where_the_secret_lives_is_not_a_secret(self) -> None:
        # Matt's servers pass "--secret GITHUB_PERSONAL_TOKEN": the name of a vault entry, looked up at start
        for value in ("GITHUB_PERSONAL_TOKEN", "${API_KEY}", "$API_KEY", "%API_KEY%"):
            for args in (["--secret", value], [f"--token={value}"]):
                with self.subTest(args=args):
                    s = srv(command="node", args=args)
                    self.assertNotIn("secret_in_config", codes(s))
                    self.assertEqual(r.masked(s.public())["args"], args)
        url = "https://mcp.example.test/sse?token=${TOKEN}"
        self.assertNotIn("secret_in_config", codes(srv(type="http", url=url)))
        self.assertEqual(r.masked(srv(type="http", url=url).public())["url"], url)
        # a real key in capitals is still caught by its known prefix
        self.assertIn("secret_in_config", codes(srv(command="x", args=["--secret", "AKIAABCDEFGHIJKLMNOP"])))

    def test_text_a_server_printed_has_its_spotted_secrets_masked(self) -> None:
        s = srv(command="node", args=["x.js", "--password", "correct-horse", "--token=hunter2hunter2"],
                url="https://mcp.example.test/sse?api_key=plainvalue99")
        text = "bad password correct-horse; token hunter2hunter2; url key plainvalue99; ghp_abcdefghijklmnopqrstuvwxyz0123"
        clean = r.scrub(text, s.public())
        for secret in ("correct-horse", "hunter2hunter2", "plainvalue99", "ghp_abc"):
            self.assertNotIn(secret, clean)
        self.assertIn("bad password", clean)

    def test_env_values_are_not_reported_as_written_in_plain_sight_by_this_note(self) -> None:
        # env values live in the config too, but they are where secrets belong and are never shown
        self.assertNotIn("secret_in_config", codes(srv(command="x", env={"API_KEY": "sk-ant-abcdef1234567890abcdef"})))

    def test_packages_fetched_fresh_on_every_start_get_a_review_note(self) -> None:
        for args in (["-y", "@modelcontextprotocol/server-github"], ["some-server@latest"]):
            self.assertIn("unpinned_package", codes(srv(command="npx", args=args)), args)
        self.assertIn("unpinned_package", codes(srv(command="uvx", args=["mcp-server-fetch"])))
        self.assertNotIn("unpinned_package", codes(srv(command="npx", args=["-y", "@scope/pkg@1.2.3"])))
        self.assertNotIn("unpinned_package", codes(srv(command="uvx", args=["mcp-server-fetch==0.6.2"])))
        self.assertNotIn("unpinned_package", codes(srv(command="node", args=["server.js"])))
        self.assertEqual(r.notes(srv(command="npx.cmd", args=["pkg"]))[0]["level"], r.REVIEW)

    def test_a_plain_http_remote_gets_a_review_note_but_this_computer_does_not(self) -> None:
        self.assertIn("plain_http", codes(srv(type="http", url="http://mcp.example.test/mcp")))
        self.assertNotIn("plain_http", codes(srv(type="http", url="http://127.0.0.1:8765/mcp")))
        self.assertNotIn("plain_http", codes(srv(type="http", url="http://localhost:3000/mcp")))
        self.assertNotIn("plain_http", codes(srv(type="http", url="https://mcp.example.test/mcp")))

    def test_a_clean_server_has_no_notes(self) -> None:
        self.assertEqual(r.notes(srv(command="node", args=["server.js", "--port", "3000"])), [])


if __name__ == "__main__":
    unittest.main()
