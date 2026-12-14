"""Windows runs .cmd/.bat programs through cmd.exe, which treats &, |, %, ^ and friends as syntax even inside
arguments. Skill paths and names come from whoever wrote the skill, so the runner refuses to hand such text to a
batch file rather than let it become a command."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from skillcheck.runner import run, stream


@unittest.skipUnless(os.name == "nt", "cmd.exe only exists on Windows")
class BatchArgumentsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-bat-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.script = self.tmp / "echoargs.cmd"
        self.script.write_text("@echo off\r\necho ARGS %*\r\n", encoding="ascii")
        self.marker = self.tmp / "pwned.txt"

    def test_plain_arguments_reach_the_batch_file(self):
        res = run([str(self.script), str(self.tmp / "my skill")], timeout=30)
        self.assertEqual(res.rc, 0, res.stderr)
        self.assertIn("ARGS", res.stdout)

    def test_shell_syntax_in_an_argument_is_refused_by_run_and_stream(self):
        evil = f"x&echo hacked> \"{self.marker}\""
        for call in (lambda: run([str(self.script), evil], timeout=30),
                     lambda: stream([str(self.script), evil], timeout=30)):
            res = call()
            self.assertNotEqual(res.rc, 0)
            self.assertIn("cmd.exe", res.stderr)
        self.assertFalse(self.marker.exists())

    def test_percent_expansion_is_refused(self):
        res = run([str(self.script), "%USERPROFILE%"], timeout=30)
        self.assertNotEqual(res.rc, 0)
        self.assertNotIn(os.environ.get("USERPROFILE", "never-there"), res.stdout)


if __name__ == "__main__":
    unittest.main()
