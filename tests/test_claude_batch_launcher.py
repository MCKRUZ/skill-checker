"""An npm install of Claude Code puts `claude.cmd` on PATH, a batch file that cmd.exe parses. The runner refuses
to hand a batch file arguments with cmd.exe syntax, so the maker and the LLM checker must pass their settings as
files and their prompt on stdin: nothing quoted or multi-line on the command line."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skillcheck.adapters import live
from skillcheck.runner import has_cmd_syntax
from skillcheck.service import makers
from skillcheck.service.makers import ClaudeMaker, MakeRequest

RESULT = '{"type":"result","subtype":"success","result":"done","total_cost_usd":0}'


@unittest.skipUnless(os.name == "nt", "batch files are a Windows feature")
class ClaudeBatchLauncherTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-claudecmd-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.claude = self.tmp / "bin" / "claude.cmd"
        self.claude.parent.mkdir()
        # Reads its stdin (the prompt) and answers the way `claude -p --output-format stream-json` ends.
        self.claude.write_text(f"@echo off\r\nmore > nul\r\necho {RESULT}\r\n", encoding="utf-8")
        self.work = self.tmp / "work"
        self.work.mkdir()

    def test_the_maker_runs_through_a_batch_file_claude(self):
        req = MakeRequest(workdir=self.work, brief='Fix "this" & that\nand more', mode="improve", model="", timeout=60)
        with mock.patch.object(makers, "which", lambda name: str(self.claude)):
            result = ClaudeMaker().make(req)

        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.summary, "done")

    def test_the_llm_checker_runs_through_a_batch_file_claude(self):
        with mock.patch.object(live, "which", lambda name: str(self.claude)), \
                mock.patch.dict("os.environ", {}, clear=False) as env:
            env.pop("ANTHROPIC_API_KEY", None)
            answer = live.LLM("claude-haiku-5-5").ask('Which skill fits "this request"?\nList them & explain.')

        self.assertIn("done", answer)


class ClaudeCommandTest(unittest.TestCase):
    def test_no_maker_argument_has_cmd_syntax_and_settings_come_from_files(self):
        folder = Path(tempfile.mkdtemp(prefix="skillcheck-claudecfg-"))
        self.addCleanup(shutil.rmtree, folder, True)
        cmd = ClaudeMaker().command(MakeRequest(workdir=Path("."), brief="", mode="improve", model=""), folder)

        self.assertEqual([a for a in cmd[1:] if has_cmd_syntax(a)], [])
        settings = json.loads(Path(cmd[cmd.index("--settings") + 1]).read_text(encoding="utf-8"))
        self.assertTrue(settings["disableAllHooks"])
        mcp = json.loads(Path(cmd[cmd.index("--mcp-config") + 1]).read_text(encoding="utf-8"))
        self.assertEqual(mcp, {"mcpServers": {}})


if __name__ == "__main__":
    unittest.main()
