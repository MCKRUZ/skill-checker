"""No test may start NVIDIA's harbor or a real Tier 3 run: on 2026-12-18 one such run left this machine needing a
hard reset. Test discovery imports this module first (it sorts first), and importing it makes every later attempt
to start either one fail the test loudly instead of running. The same goes for a real call to Claude's API, which
costs money."""
import subprocess
import unittest
import urllib.request
from pathlib import Path

_REAL_POPEN = subprocess.Popen


def is_agent_run(cmd: object) -> bool:
    """harbor or SkillEvaluator asked for a Tier 3 evaluation, started directly or through python."""
    args = [str(a) for a in cmd] if isinstance(cmd, (list, tuple)) else str(cmd).split()
    if not args:
        return False
    names = [Path(a).name.lower().removesuffix(".exe").removesuffix(".cmd") for a in args]
    return "harbor" in names or ("tier3" in names and "evaluate" in names)


class _GuardedPopen(_REAL_POPEN):  # type: ignore[misc, valid-type]
    def __init__(self, args, *rest, **kwargs):
        if is_agent_run(args):
            # Not an OSError: the runner reports those as a failed start, which would hide the attempt.
            raise AssertionError(f"a test tried to start an agent run: {args!r}")
        super().__init__(args, *rest, **kwargs)


subprocess.Popen = _GuardedPopen  # type: ignore[misc]

_REAL_URLOPEN = urllib.request.urlopen


def _guarded_urlopen(url, *args, **kwargs):
    address = getattr(url, "full_url", url)
    if "api.anthropic.com" in str(address):
        raise AssertionError(f"a test tried to make a paid call: {address}")
    return _REAL_URLOPEN(url, *args, **kwargs)


urllib.request.urlopen = _guarded_urlopen


class NoAgentRunsTest(unittest.TestCase):
    def test_starting_harbor_fails_the_test_instead_of_running(self):
        with self.assertRaises(AssertionError):
            subprocess.Popen([r"C:\nowhere\Scripts\harbor.exe", "--version"])
        with self.assertRaises(AssertionError):
            subprocess.Popen(["python", "-c", "...", r"C:\nowhere\Scripts\harbor.exe", "--version"])

    def test_a_tier3_evaluation_through_skillevaluators_python_is_refused_too(self):
        with self.assertRaises(AssertionError):
            subprocess.Popen(["python", "-c", "...", "skillevaluator", "tier3", "evaluate", "C:/skill"])

    def test_a_paid_call_to_claude_fails_the_test_instead_of_being_made(self):
        with self.assertRaises(AssertionError):
            urllib.request.urlopen("https://api.anthropic.com/v1/messages")

    def test_other_programs_still_start(self):
        self.assertFalse(is_agent_run(["python", "-c", "print(1)"]))
        self.assertFalse(is_agent_run(["skillevaluator", "tier1", "C:/skill"]))
