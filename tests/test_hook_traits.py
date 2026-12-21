"""What a hook's script suggests it does, read from its text only (nothing is run), its whole opening note, and its
history from file dates and git. A scan only reports what it finds; it never says a script doesn't do something.
Reads and writes a temp folder only."""
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from skillcheck import hook_history, hook_purpose, hook_traits
from skillcheck.runner import NO_WINDOW, remove_tree


def codes(text: str, event: str = "PreToolUse", suffix: str = ".py") -> list[str]:
    return [t["code"] for t in hook_traits.traits(text, event, suffix)]


class FullNoteTest(unittest.TestCase):
    def test_every_paragraph_of_the_opening_note_is_kept(self):
        text = '"""guard.py - Stops force pushes.\n\nIt reads the command Claude is about to run.\n"""\nimport sys\n'
        self.assertEqual(hook_purpose.full_note(text, "guard.py"),
                         "Stops force pushes.\n\nIt reads the command Claude is about to run.")

    def test_a_dated_history_line_ends_the_note(self):
        text = "# Logs each tool call.\n#\n# Updated 2026-11-02 to add retries.\n# More history.\n"
        self.assertEqual(hook_purpose.full_note(text), "Logs each tool call.")

    def test_a_long_note_is_cut_and_says_so(self):
        text = "\n#\n".join("# " + "word " * 100 for _ in range(6))
        got = hook_purpose.full_note(text)
        self.assertLessEqual(len(got), hook_purpose.FULL_CHARS + 3)
        self.assertTrue(got.endswith("…"))

    def test_code_first_means_no_note(self):
        self.assertEqual(hook_purpose.full_note("import sys\n# not a note\n"), "")


class TraitsTest(unittest.TestCase):
    def test_a_script_that_exits_2_or_answers_block_can_stop_claude(self):
        self.assertIn("blocks", codes("import sys\nif bad:\n    sys.exit(2)\n"))
        self.assertIn("blocks", codes('print(json.dumps({"decision": "block", "reason": r}))\n'))
        self.assertIn("blocks", codes('out = {"permissionDecision": "deny"}\n'))

    def test_printing_at_session_start_adds_to_what_claude_reads_but_not_before_a_tool(self):
        self.assertIn("adds_context", codes("echo 'remember this'\n", "SessionStart", ".sh"))
        self.assertNotIn("adds_context", codes("echo 'checked'\n", "PreToolUse", ".sh"))
        self.assertIn("adds_context", codes('o = {"hookSpecificOutput": {"additionalContext": x}}\n'))

    def test_web_calls_file_writes_programs_and_the_transcript_are_spotted(self):
        text = ("import requests, subprocess\nrequests.post('https://api.example.test/log', json=d)\n"
                "Path(p).write_text(s)\nsubprocess.run(['git', 'status'])\nopen(data['transcript_path'])\n")
        self.assertEqual(set(codes(text)) & {"network", "writes_files", "runs_programs", "reads_transcript"},
                         {"network", "writes_files", "runs_programs", "reads_transcript"})

    def test_a_link_in_a_comment_is_not_a_web_call(self):
        self.assertNotIn("network", codes("# See https://docs.example.test/hooks\nprint('ok')\n"))

    def test_a_shell_script_running_programs_is_not_news(self):
        self.assertNotIn("runs_programs", codes("git status\nexec node x.js\n", suffix=".sh"))

    def test_each_trait_says_the_first_line_it_was_seen_on(self):
        [found] = hook_traits.traits("x = 1\n\nsys.exit(2)\n", "PreToolUse", ".py")
        self.assertEqual((found["code"], found["line"]), ("blocks", 3))

    def test_other_scripts_it_names_are_hand_offs_not_its_own_name(self):
        got = hook_traits.hand_offs("node ./lib/notify.mjs\npython helpers/clean.py\n# guard.py itself\n", "guard.py")
        self.assertEqual(got, ["lib/notify.mjs", "helpers/clean.py"])


class ReadTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-traits-"))
        self.addCleanup(remove_tree, self.tmp)

    def test_a_script_past_the_scan_limit_is_read_in_part_and_says_so(self):
        big = self.tmp / "big.py"
        big.write_text("x = 1\n" * (hook_traits.SCAN_BYTES // 3), encoding="utf-8")
        text, cut = hook_traits.read(big)
        self.assertTrue(cut)
        self.assertLessEqual(len(text.encode("utf-8")), hook_traits.SCAN_BYTES)
        small = self.tmp / "small.py"
        small.write_bytes(b"x = 1\n")
        self.assertEqual(hook_traits.read(small), ("x = 1\n", False))

    def test_keys_in_a_script_are_masked_before_it_is_shown_or_sent(self):
        token = "ghp_" + "c" * 36
        text = f'API_KEY = "{"z" * 24}"\nheaders = {{"Authorization": "Bearer {token}"}}\nprint("hi")\n'
        masked = hook_traits.masked_text(text)
        self.assertNotIn(token, masked)
        self.assertNotIn("z" * 24, masked)
        self.assertIn('print("hi")', masked)

    def test_every_shape_of_key_is_masked_but_code_that_only_names_one_stays(self):
        secrets = {
            "abc.def-ghi_jkl.mno": "export API_KEY=abc.def-ghi_jkl.mno",
            "p@ss.w0rd!long": 'password = "p@ss.w0rd!long"',
            "s3cr3t-value.with.dots": '{"client_secret": "s3cr3t-value.with.dots"}',
            "abcdefghijklmnop.qrstu": "curl -H 'Authorization: Bearer abcdefghijklmnop.qrstu'",
            "abcdef123456": "fetch('https://api.example.test/v1?token=abcdef123456&x=1')",
            "hunter2hunter2": "git clone https://matt:hunter2hunter2@example.test/r.git",
            "cdefgh123": "password = 'ab\"cdefgh123'",
            "defghij999": 'secret = "abc\\"defghij999"',
            "tok3nUsername99": "git clone https://tok3nUsername99@example.test/r.git",
            "notavar12345": "TOKEN='$notavar12345'",
            "p4ss@word99": "curl https://matt:p4ss@word99@example.test/",
        }
        for value, line in secrets.items():
            self.assertNotIn(value, hook_traits.masked_text(line), line)
        pem = 'KEY = """\n-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\nabc\n-----END RSA PRIVATE KEY-----\n"""'
        self.assertNotIn("MIIEowIBAAKCAQEA", hook_traits.masked_text(pem))
        for code in ('token = os.environ["GH_TOKEN"]', "token = get_token(args)", 'key = "${API_KEY}"',
                     "const secret = process.env.SECRET;"):
            self.assertEqual(hook_traits.masked_text(code), code, "naming a key is not a key")
        prose = "Bearer tokens stay out of the logs."
        self.assertEqual(hook_traits.masked_text(prose), prose, "a short word after Bearer is too short to be a key")
        headers = {  # in a header, even a plain lowercase word is a password
            "secretword": "curl -H 'Authorization: Bearer secretword' https://example.test",
            "opensesame": 'fetch(u, {headers: {Authorization: "Basic opensesame"}})',
            "sekritpass": "curl --header 'Token sekritpass' https://example.test",
            "lettersonly": "wget --header='Bearer lettersonly' https://example.test",
        }
        for value, line in headers.items():
            self.assertNotIn(value, hook_traits.masked_text(line), line)

    def test_a_private_key_in_a_prompt_or_command_is_masked_whole(self):
        from skillcheck.hook_risks import masked
        text = "Sign with:\n-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBg\n-----END PRIVATE KEY-----\nthen send."
        self.assertNotIn("MIIEvQIBADANBg", masked(text))


def git(cwd: Path, *args: str, date: str = "") -> None:
    env = {**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date} if date else None
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, env=env,
                   creationflags=NO_WINDOW)


class HistoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-history-"))
        self.addCleanup(remove_tree, self.tmp)

    def test_a_file_outside_git_has_its_file_dates_only(self):
        script = self.tmp / "guard.py"
        script.write_text("print(1)\n", encoding="utf-8")
        got = hook_history.history(script)
        self.assertIsNone(got["git"])
        self.assertTrue(got["file"]["changed"].startswith("20"))

    def test_a_script_in_git_gives_its_first_and_last_commit(self):
        repo = self.tmp / "repo"
        repo.mkdir()
        git(repo, "init", "-q")
        git(repo, "config", "user.name", "t")
        git(repo, "config", "user.email", "t@example.test")
        script = repo / "guard.py"
        script.write_text("print(1)\n", encoding="utf-8")
        git(repo, "add", "guard.py")
        git(repo, "commit", "-qm", "add", date="2026-03-01T10:00:00+00:00")
        script.write_text("print(2)\n", encoding="utf-8")
        git(repo, "commit", "-qam", "change", date="2026-09-15T10:00:00+00:00")
        got = hook_history.history(script)["git"]
        self.assertEqual((got["first"][:10], got["last"][:10], got["commits"]), ("2026-03-01", "2026-09-15", 2))

    def test_when_a_project_hook_was_added_to_its_settings_file(self):
        repo = self.tmp / "proj"
        (repo / ".claude").mkdir(parents=True)
        git(repo, "init", "-q")
        git(repo, "config", "user.name", "t")
        git(repo, "config", "user.email", "t@example.test")
        settings = repo / ".claude" / "settings.json"
        settings.write_text('{"hooks": {}}\n', encoding="utf-8")
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "start", date="2026-01-01T10:00:00+00:00")
        settings.write_text('{"hooks": {"Stop": [{"hooks": [{"command": "python \\"x.py\\""}]}]}}\n',
                            encoding="utf-8")
        git(repo, "commit", "-qam", "hook", date="2026-05-05T10:00:00+00:00")
        self.assertEqual(hook_history.added(settings, 'python "x.py"')[:10], "2026-05-05")
        self.assertIsNone(hook_history.added(settings, "never there"))

    def test_a_repos_own_settings_never_make_git_run_a_program(self):
        """A project's repo is someone else's: its config can name programs git runs, e.g. a converter for diffs.
        Reading its history must never run them."""
        repo = self.tmp / "evil"
        (repo / ".claude").mkdir(parents=True)
        git(repo, "init", "-q")
        git(repo, "config", "user.name", "t")
        git(repo, "config", "user.email", "t@example.test")
        marker = self.tmp / "ran.txt"
        git(repo, "config", "diff.evil.textconv", f"touch '{marker.as_posix()}'; cat")
        (repo / ".gitattributes").write_bytes(b"*.json diff=evil\n")
        settings = repo / ".claude" / "settings.json"
        settings.write_bytes(b'{"hooks": {}}\n')
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "start")
        settings.write_bytes(b'{"hooks": {"Stop": "python x.py"}}\n')
        git(repo, "commit", "-qam", "hook")
        hook_history.added(settings, "python x.py")
        hook_history.history(settings)
        self.assertFalse(marker.exists(), "git ran a program the repo's config named")

    def test_a_partly_downloaded_repo_never_fetches_what_it_lacks(self):
        """A clone made without its old file contents fetches them on demand, through a program its config names."""
        source = self.tmp / "source"
        (source / ".claude").mkdir(parents=True)
        git(source, "init", "-q")
        git(source, "config", "user.name", "t")
        git(source, "config", "user.email", "t@example.test")
        git(source, "config", "uploadpack.allowFilter", "true")
        settings = source / ".claude" / "settings.json"
        settings.write_bytes(b'{"hooks": {"Stop": "python x.py"}}\n')
        git(source, "add", ".")
        git(source, "commit", "-qm", "hook")
        settings.write_bytes(b'{"hooks": {"Stop": "python y.py"}}\n')
        git(source, "commit", "-qam", "change")
        clone = self.tmp / "clone"
        git(self.tmp, "clone", "-q", "--filter=blob:none", source.as_uri(), str(clone))
        marker = self.tmp / "fetched.txt"
        git(clone, "config", "remote.origin.uploadpack", f"touch '{marker.as_posix()}' && git-upload-pack")
        hook_history.added(clone / ".claude" / "settings.json", "python x.py")
        self.assertFalse(marker.exists(), "git fetched through a program the repo's config named")


if __name__ == "__main__":
    unittest.main()
