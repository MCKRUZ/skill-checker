"""runner.stream: the long-running child process used by makers (stdin prompt, live lines, cancel, timeout)."""
import sys
import threading
import time
import unittest

from skillcheck.runner import stream

ECHO = "import sys\nfor line in sys.stdin:\n    print(line.strip().upper(), flush=True)\n"
SLOW = "import time\nprint('started', flush=True)\ntime.sleep(60)\n"


class StreamTest(unittest.TestCase):
    def test_feeds_stdin_and_reports_each_line_as_it_arrives(self):
        lines: list[str] = []
        res = stream([sys.executable, "-c", ECHO], input_text="one\ntwo\n", on_line=lines.append, timeout=30)
        self.assertEqual(res.rc, 0)
        self.assertEqual(lines, ["ONE", "TWO"])
        self.assertIn("TWO", res.stdout)

    def test_cancel_kills_the_child_promptly(self):
        cancel = threading.Event()
        lines: list[str] = []

        def on_line(line: str) -> None:
            lines.append(line)
            cancel.set()

        start = time.time()
        res = stream([sys.executable, "-c", SLOW], on_line=on_line, cancel=cancel, timeout=120)
        self.assertLess(time.time() - start, 15)
        self.assertTrue(res.cancelled)
        self.assertEqual(lines, ["started"])

    def test_timeout_kills_the_child(self):
        res = stream([sys.executable, "-c", SLOW], timeout=2)
        self.assertTrue(res.timed_out)
        self.assertNotEqual(res.rc, 0)

    def test_missing_program_is_reported_not_raised(self):
        res = stream(["definitely-not-a-real-program-xyz"], timeout=5)
        self.assertEqual(res.rc, -2)


if __name__ == "__main__":
    unittest.main()
