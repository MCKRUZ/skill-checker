"""The engine as the desktop app sees it: a separate process spoken to over JSON lines."""
from __future__ import annotations

import unittest

from engine_client import EXAMPLES, FAST_TOOLS, EngineClient


class ServiceProtocolTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = EngineClient()

    @classmethod
    def tearDownClass(cls):
        cls.engine.close()

    def test_import_then_check_streams_progress_and_records_a_verdict(self):
        e = self.engine
        done = e.run_job("skills.import", {"source": str(EXAMPLES / "library" / "good-skill")})
        self.assertEqual(done["status"], "done", done)
        skill_id = done["result"]["skill_ids"][0]

        skills = e.call("skills.list")
        self.assertEqual([s["name"] for s in skills if s["id"] == skill_id], ["good-skill"])
        self.assertEqual(skills[0]["latest_version"]["number"], 1)

        tools = [t["id"] for t in e.call("tools.list")]
        e.call("settings.update", {"changes": {"skip": [t for t in tools if t not in FAST_TOOLS]}})
        done = e.run_job("checks.start", {"skill_id": skill_id})
        self.assertEqual(done["status"], "done", done)
        self.assertEqual(done["result"]["verdict"], "INCOMPLETE")      # only built-in tools ran
        job_events = [ev for ev in e.all_events if ev["data"].get("job") == done["id"]]
        names = [ev["event"] for ev in job_events]
        started = next(ev["data"] for ev in job_events if ev["event"] == "check.started")
        per_skill_tools = [t for t in started["tools"] if t["scope"] == "skill"]
        self.assertEqual(names.count("check.tool_done"), len(per_skill_tools))   # one progress event per tool
        self.assertIn("check.skill_scored", names)

        report = e.call("checks.report", {"check_id": done["result"]["id"]})
        self.assertEqual(report["report"]["results"][0]["skill"]["name"], "good-skill")
        detail = e.call("skills.get", {"skill_id": skill_id})
        self.assertEqual(detail["stage"], "needs_review")
        self.assertEqual(len(detail["versions"][0]["checks"]), 1)

    def test_reimporting_an_unchanged_skill_does_not_duplicate_it(self):
        e = self.engine
        src = str(EXAMPLES / "library" / "commit-helper")
        first = e.run_job("skills.import", {"source": src})["result"]["skill_ids"]
        second = e.run_job("skills.import", {"source": src})["result"]["skill_ids"]
        self.assertEqual(first, second)
        detail = e.call("skills.get", {"skill_id": first[0]})
        self.assertEqual(len(detail["versions"]), 1)

    def test_files_of_a_version_can_be_read_but_not_outside_it(self):
        e = self.engine
        sid = e.run_job("skills.import", {"source": str(EXAMPLES / "library" / "good-skill")})["result"]["skill_ids"][0]
        vid = e.call("skills.get", {"skill_id": sid})["versions"][0]["id"]
        files = [f["path"] for f in e.call("versions.files", {"version_id": vid})]
        self.assertIn("SKILL.md", files)
        self.assertIn("name:", e.call("versions.read_file", {"version_id": vid, "path": "SKILL.md"})["text"])
        escape = e.request("versions.read_file", {"version_id": vid, "path": "../../../../app.db"})
        self.assertEqual(escape["error"]["type"], "api")

    def test_errors_are_replies_not_crashes(self):
        e = self.engine
        self.assertEqual(e.request("no.such.method")["error"]["type"], "unknown_method")
        self.assertEqual(e.request("skills.get", {"skill_id": "nope"})["error"]["type"], "api")
        self.assertEqual(e.request("settings.update", {"changes": {"workers": 99}})["error"]["type"], "api")
        failed = e.run_job("skills.import", {"source": "Z:/definitely/not/here"})
        self.assertEqual(failed["status"], "error")
        self.assertIn("Not found", failed["error"])
        self.assertEqual(e.call("app.info")["version"], e.ready["version"])   # still alive


if __name__ == "__main__":
    unittest.main()
