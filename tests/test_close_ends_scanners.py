"""Closing the app closes the engine's stdin. A scanner still running at that moment must end with the engine,
not keep running on its own. This drives a real `skillcheck serve`: a check whose only tool is a stand-in
scanner that writes a heartbeat file and sleeps, then the app's side of the pipe closes."""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

from engine_client import EXAMPLES, EngineClient
from skillcheck.runner import remove_tree

SLEEPER = """
import sys, time
from pathlib import Path
beat = Path(sys.argv[1])
while True:
    beat.write_text(str(time.time()), encoding="utf-8")
    time.sleep(0.2)
"""


class CloseEndsScannersTest(unittest.TestCase):
    def test_a_running_scanner_stops_when_the_app_closes(self):
        tmp = Path(tempfile.mkdtemp(prefix="skillcheck-close-"))
        self.addCleanup(remove_tree, tmp)
        script, beat = tmp / "sleeper.py", tmp / "beat.txt"
        script.write_text(SLEEPER, encoding="utf-8")

        e = EngineClient()
        self.addCleanup(e.close)
        recipe = {"id": "sleeper", "kind": "security", "command": [sys.executable, str(script), str(beat)],
                  "parse": {"format": "exit_code"}, "timeout": 600}
        e.call("recipes.save", {"text": json.dumps(recipe)})
        skill_id = e.run_job("skills.import", {"source": str(EXAMPLES / "library" / "good-skill")})["result"][
            "skill_ids"][0]
        tools = [t["id"] for t in e.call("tools.list")]
        self.assertIn("sleeper", tools)
        e.call("settings.update", {"changes": {"skip": [t for t in tools if t != "sleeper"]}})
        e.call("checks.start", {"skill_id": skill_id})

        deadline = time.time() + 60
        while not beat.exists() and time.time() < deadline:
            time.sleep(0.2)
        self.assertTrue(beat.exists(), "the stand-in scanner never started")

        e.close()
        time.sleep(2)                       # any kill has landed; a live scanner beats every 0.2 s
        last = beat.read_text(encoding="utf-8")
        time.sleep(2)
        self.assertEqual(beat.read_text(encoding="utf-8"), last, "the scanner kept running after the app closed")


if __name__ == "__main__":
    unittest.main()
