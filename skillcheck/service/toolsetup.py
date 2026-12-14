"""Installing the outside checkers from the app. Only the packages listed here can be installed: the UI sends a
tool id, never a command or a package name. Each goes into its own isolated uv environment."""
from __future__ import annotations

from ..runner import refresh_tools, run, which
from .jobs import Job
from .protocol import ApiError

# tool id -> (installer, arguments after `uv tool install --upgrade` / `go install`)
INSTALLERS: dict[str, tuple[str, list[str]]] = {
    "cisco": ("uv", ["cisco-ai-skill-scanner"]),
    "skillspector": ("uv", ["--python", "3.13", "skillspector"]),
    "skillguard": ("uv", ["skillguard-cli"]),
    "skillscan": ("uv", ["skillscan"]),
    "skillscan-predict": ("uv", ["skillscan"]),
    "skillscan-test": ("uv", ["skillscan"]),
    "snyk": ("uv", ["snyk-agent-scan"]),
    "skills-ref": ("uv", ["skills-ref"]),
    "skillevaluator-t1": ("uv", ["--python", "3.13", "skillevaluator"]),
    "skillevaluator-t2": ("uv", ["--python", "3.13", "skillevaluator"]),
    "skillevaluator-t3": ("uv", ["--python", "3.13", "skillevaluator[tier3]"]),
    "skill-validator": ("go", ["github.com/agent-ecosystem/skill-validator/cmd/skill-validator@latest"]),
}


def installable(tool_id: str) -> bool:
    return tool_id in INSTALLERS


def install(job: Job, tool_id: str) -> dict:
    if tool_id not in INSTALLERS:
        raise ApiError(f"{tool_id} can't be installed from the app")
    kind, args = INSTALLERS[tool_id]
    exe = which(kind)
    if not exe:
        need = "uv (https://docs.astral.sh/uv/)" if kind == "uv" else "Go (https://go.dev/dl/)"
        raise ApiError(f"Installing {tool_id} needs {need}, which isn't installed")
    cmd = [exe, "tool", "install", "--upgrade", *args] if kind == "uv" else [exe, "install", *args]
    job.step(f"Running: {' '.join([kind, *cmd[1:]])}")
    res = run(cmd, timeout=900)
    tail = "\n".join((res.stderr or res.stdout).strip().splitlines()[-8:])
    if res.rc != 0:
        raise ApiError(f"Install failed (exit {res.rc}): {tail}")
    refresh_tools()          # the new tool's entry points and shims must be found from now on
    job.step("Installed")
    return {"tool": tool_id, "output": tail}
