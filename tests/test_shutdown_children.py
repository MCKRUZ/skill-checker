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
