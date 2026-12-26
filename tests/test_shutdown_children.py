"""When the app closes, the engine cancels its jobs and exits. Scanners it started with run() can't see a cancel,
and one can run for an hour; they must be ended with the engine, not left running on their own."""
import sys
import threading
import time
import unittest

from skillcheck import runner


class ShutdownChildrenTest(unittest.TestCase):
    def test_stop_all_ends_a_running_scanner_at_once(self):
        results = []
        t = threading.Thread(target=lambda: results.append(
            runner.run([sys.executable, "-c", "import time; time.sleep(60)"], timeout=120)))
        t.start()
        deadline = time.time() + 10
        while not runner.running_children() and time.time() < deadline:
            time.sleep(0.05)
        self.assertTrue(runner.running_children(), "the scanner never started")

        started = time.time()
        runner.stop_all_children()
        t.join(15)

        self.assertFalse(t.is_alive())
        self.assertLess(time.time() - started, 15)
        self.assertNotEqual(results[0].rc, 0)
        self.assertEqual(runner.running_children(), [])

    def test_a_finished_scanner_is_forgotten(self):
        res = runner.run([sys.executable, "-c", "print('ok')"], timeout=30)
        self.assertEqual(res.stdout.strip(), "ok")
        self.assertEqual(runner.running_children(), [])


if __name__ == "__main__":
    unittest.main()


class EveryChildGoesThroughTheRunnerTest(unittest.TestCase):
    """stop_all_children() can only end what the runner started. This walks every engine module's AST (not a grep)
    for a direct subprocess call; the CLI's tool installer and the runner itself are the only places allowed one, with
    the sealed box's starter script and its eval helper, which run in a Linux container and never in the engine."""

    ALLOWED = {"runner.py", "cli.py", "sandbox/entry.py", "sandbox/eval_answers.py"}

    def test_no_engine_module_starts_a_process_itself(self):
        import ast
        from pathlib import Path

        package = Path(runner.__file__).resolve().parent
        offenders = []
        for path in sorted(package.rglob("*.py")):
            if path.relative_to(package).as_posix() in self.ALLOWED:
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and \
                        isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess":
                    offenders.append(f"{path.relative_to(package.parent)}:{node.lineno}")
        self.assertEqual(offenders, [])

    def test_a_child_is_ended_when_waiting_on_it_fails(self):
        # subprocess.run killed its child on any exception; run() must too, or the child outlives its tracking.
        from unittest import mock

        real = runner.subprocess.Popen.communicate
        seen = []

        def failing(self, input=None, timeout=None):
            if not seen:
                seen.append(self)
                raise RuntimeError("interrupted")
            return real(self, input, timeout)

        with mock.patch.object(runner.subprocess.Popen, "communicate", failing), self.assertRaises(RuntimeError):
            runner.run([sys.executable, "-c", "import time; time.sleep(60)"], timeout=120)

        self.assertIsNotNone(seen[0].poll(), "the child is still running")
        self.assertEqual(runner.running_children(), [])
