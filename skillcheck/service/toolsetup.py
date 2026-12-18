"""Installing the outside checkers from the app. Only the packages listed here can be installed: the UI sends a
tool id, never a command or a package name. Each goes into its own isolated uv environment."""
from __future__ import annotations

from ..runner import refresh_tools, run, which
from .jobs import Job
from .protocol import ApiError

# tool id -> arguments after `uv tool install --upgrade`
INSTALLERS: dict[str, list[str]] = {
    "cisco": ["cisco-ai-skill-scanner"],
    "skillspector": ["--python", "3.13", "skillspector"],
    "skillguard": ["skillguard-cli"],
    "skillscan": ["skillscan"],
    "skillscan-predict": ["skillscan"],
    "skills-ref": ["skills-ref"],
    "skillevaluator-t1": ["--python", "3.13", "skillevaluator"],
    "skillevaluator-t2": ["--python", "3.13", "skillevaluator"],
}


def installable(tool_id: str) -> bool:
    return tool_id in INSTALLERS


def install(job: Job, tool_id: str) -> dict:
    if tool_id not in INSTALLERS:
        raise ApiError(f"{tool_id} can't be installed from the app")
    uv = which("uv")
    if not uv:
        raise ApiError(f"Installing {tool_id} needs uv (https://docs.astral.sh/uv/), which isn't installed")
    cmd = [uv, "tool", "install", "--upgrade", *INSTALLERS[tool_id]]
    job.step(f"Running: {' '.join(['uv', *cmd[1:]])}")
    res = run(cmd, timeout=900)
    tail = "\n".join((res.stderr or res.stdout).strip().splitlines()[-8:])
    if res.rc != 0:
        raise ApiError(f"Install failed (exit {res.rc}): {tail}")
    refresh_tools()          # the new tool's entry points and shims must be found from now on
    job.step("Installed")
    return {"tool": tool_id, "output": tail}
