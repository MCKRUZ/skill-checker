"""Adapter behaviour that depends on how the outside tool is invoked."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skillcheck.adapters import Context
from skillcheck.adapters import security
from skillcheck.models import Skill
from skillcheck.runner import ProcResult

SPECTOR_REPORT = {
    "risk_assessment": {"score": 20, "recommendation": "SAFE", "severity": "low"},
    "issues": [{"id": "R1", "pattern": "Shell execution", "category": "code_execution", "severity": "high",
                "location": {"file": "scripts/a.py", "start_line": 3}, "finding": "os.system"}],
    "analysis_completeness": {"coverage_percent": 100, "is_complete": True},
}


class SkillSpectorTest(unittest.TestCase):
    def test_report_is_read_from_stdout_because_file_output_is_unsupported_on_windows(self):
        # SkillSpector refuses --output on Windows ("Safe file output is unsupported on this platform").
        # The adapter must take the report from stdout and save it itself.
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            return ProcResult(0, json.dumps(SPECTOR_REPORT), "", 0.1)

        out_dir = Path(tempfile.mkdtemp())
        skill = Skill(name="s", path=str(out_dir), rel="s")
        adapter = security.SkillSpector()
        with mock.patch.object(security, "run", fake_run), \
                mock.patch.object(security.SkillSpector, "binary", lambda self: "skillspector"):
            r = adapter.run(skill, Context(out_dir=out_dir))

        self.assertNotIn("--output", calls[0])
        self.assertEqual(r.status, "ok")
        self.assertEqual(len(r.findings), 1)
        self.assertEqual(r.score, 80.0)
        self.assertTrue(Path(r.raw_file).is_file())
        self.assertEqual(json.loads(Path(r.raw_file).read_text(encoding="utf-8")), SPECTOR_REPORT)


if __name__ == "__main__":
    unittest.main()
