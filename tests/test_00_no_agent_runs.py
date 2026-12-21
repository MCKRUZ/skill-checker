"""No test may start NVIDIA's harbor or a real Tier 3 run: on 2026-12-18 one such run left this machine needing a
hard reset. Test discovery imports this module first (it sorts first), and importing it makes every later attempt
to start either one fail the test loudly instead of running. The same goes for waza, SkillOpt, any Docker container,
and a real call to Claude, through its API or the installed claude program, which costs money or allowance."""
import subprocess
import tempfile
import unittest
import urllib.request
from pathlib import Path

_REAL_POPEN = subprocess.Popen


def is_agent_run(cmd: object) -> bool:
    """harbor, waza, SkillOpt, a Docker container or image build, or SkillEvaluator asked for a Tier 3 evaluation,
    started directly or through python."""
    args = [str(a) for a in cmd] if isinstance(cmd, (list, tuple)) else str(cmd).split()
    if not args:
        return False
    names = [Path(a).name.lower().removesuffix(".exe").removesuffix(".cmd") for a in args]
    docker = names[0] == "docker" and bool({"run", "create", "start", "exec", "build", "compose"} & set(names[1:]))
    skillopt = any(n.split(".")[0] == "skillopt_sleep" for n in names)
    return (docker or skillopt or "harbor" in names or any(n.startswith("waza") for n in names)
            or ("tier3" in names and "evaluate" in names))


def is_claude_run(cmd: object) -> bool:
    """The installed claude answering a prompt or running a plugin's evals. Tests may start a stand-in of that name,
    which lives in a temp folder."""
    args = [str(a) for a in cmd] if isinstance(cmd, (list, tuple)) else str(cmd).split()
    started = [Path(a) for a in args[:4] if Path(a).stem.lower() == "claude"]
    temp = Path(tempfile.gettempdir()).resolve()
    paid = bool({"-p", "--print"} & set(args)) or ("plugin" in args and "eval" in args)
    return paid and any(not p.resolve().is_relative_to(temp) for p in started)


class _GuardedPopen(_REAL_POPEN):  # type: ignore[misc, valid-type]
    def __init__(self, args, *rest, **kwargs):
        if is_agent_run(args) or is_claude_run(args):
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
    def test_the_installed_claude_is_refused_but_a_stand_in_is_not(self):
        with self.assertRaises(AssertionError):
            subprocess.Popen([r"C:\nowhere\claude.exe", "-p", "--model", "x"])
        self.assertFalse(is_claude_run([str(Path(tempfile.gettempdir()) / "t" / "claude.cmd"), "-p"]))

    def test_a_plugin_eval_or_a_long_print_flag_is_refused_too(self):
        for cmd in ([r"C:\nowhere\claude.exe", "plugin", "eval", "--no-publish", "x"],
                    ["claude", "--print", "hi"]):
            with self.subTest(cmd), self.assertRaises(AssertionError):
                subprocess.Popen(cmd)
        self.assertFalse(is_claude_run(["claude", "plugin", "list"]))

    def test_starting_harbor_fails_the_test_instead_of_running(self):
        with self.assertRaises(AssertionError):
            subprocess.Popen([r"C:\nowhere\Scripts\harbor.exe", "--version"])
        with self.assertRaises(AssertionError):
            subprocess.Popen(["python", "-c", "...", r"C:\nowhere\Scripts\harbor.exe", "--version"])

    def test_a_tier3_evaluation_through_skillevaluators_python_is_refused_too(self):
        with self.assertRaises(AssertionError):
            subprocess.Popen(["python", "-c", "...", "skillevaluator", "tier3", "evaluate", "C:/skill"])

    def test_waza_skillopt_and_docker_containers_are_refused_too(self):
        for cmd in (["waza-windows-amd64.exe", "run", "eval.yaml"], ["python", "-m", "skillopt_sleep", "run"],
                    ["docker", "run", "x"], [r"C:\Docker\docker.exe", "start", "x"], ["docker", "build", "."]):
            with self.subTest(cmd), self.assertRaises(AssertionError):
                subprocess.Popen(cmd)

    def test_a_paid_call_to_claude_fails_the_test_instead_of_being_made(self):
        with self.assertRaises(AssertionError):
            urllib.request.urlopen("https://api.anthropic.com/v1/messages")

    def test_other_programs_still_start(self):
        self.assertFalse(is_agent_run(["python", "-c", "print(1)"]))
        self.assertFalse(is_agent_run(["docker", "info"]))
        self.assertFalse(is_agent_run(["skillevaluator", "tier1", "C:/skill"]))
