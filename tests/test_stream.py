"""runner.stream: the long-running child process used by makers (stdin prompt, live lines, cancel, timeout)."""
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from skillcheck import runner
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

    def test_a_child_that_goes_silent_is_killed_after_the_stall_limit(self):
        # Tier 3 sat silent for 20 minutes inside Avast's sandbox; an hour-long timeout can't catch that in time.
        start = time.time()
        res = stream([sys.executable, "-c", SLOW], timeout=120, stall_timeout=2)
        self.assertLess(time.time() - start, 20)
        self.assertTrue(res.stalled)
        self.assertNotEqual(res.rc, 0)
        self.assertIn("no output for 2s", res.stderr)

    def test_a_child_that_keeps_printing_is_not_treated_as_stalled(self):
        ticking = "import time\nfor i in range(6):\n    print(i, flush=True)\n    time.sleep(0.5)\n"
        res = stream([sys.executable, "-c", ticking], timeout=60, stall_timeout=2)
        self.assertFalse(res.stalled)
        self.assertEqual(res.rc, 0)

    def test_output_on_stderr_also_counts_as_progress(self):
        ticking = "import sys, time\nfor i in range(6):\n    print(i, file=sys.stderr, flush=True)\n    time.sleep(0.5)\n"
        res = stream([sys.executable, "-c", ticking], timeout=60, stall_timeout=2)
        self.assertFalse(res.stalled)
        self.assertEqual(res.rc, 0)

    def test_direct_false_starts_the_program_named_rather_than_its_python(self):
        # The harbor start-up check must start the very launcher SkillEvaluator will start, not route around it.
        fake = {Path(sys.executable).name.lower().removesuffix(".exe"): (sys.executable, "builtins", "print")}
        with mock.patch.object(runner, "_entry_points", lambda: fake):
            routed = stream([sys.executable, "-c", "print('as is')"], timeout=30)
            as_is = stream([sys.executable, "-c", "print('as is')"], timeout=30, direct=False)
        self.assertNotIn("as is", routed.stdout)
        self.assertIn("as is", as_is.stdout)

    def test_missing_program_is_reported_not_raised(self):
        res = stream(["definitely-not-a-real-program-xyz"], timeout=5)
        self.assertEqual(res.rc, -2)


if __name__ == "__main__":
    unittest.main()
