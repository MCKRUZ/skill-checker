"""Try a hook once, as a fix would leave it, before the fix is applied: only when you click Try it.

The hook gets the JSON input Claude Code sends (code.claude.com/docs/en/hooks), naming a made-up file in a temp
folder, of the type its `if` rule names. A project's hook runs in its project, so tools installed there are found;
any other hook runs in the temp folder. It gets at most a minute, runs without a window, and everything it started
is stopped when it ends or runs out of time. What it printed comes back cut short, with keys masked.

Never run here: hooks from plugins or managed settings (skillcheck doesn't change those, so there's nothing to try),
prompt and agent hooks (they ask a model), and hooks that download code and run it, delete folders, or hold a key.
A hook written as one shell line runs in Git Bash, as Claude Code runs it on Windows.

The hook really runs: a skip-list is not a sandbox. So a project's hook is run only when Claude Code trusts that
project (it would run the hook there anyway), and the hook gets only the environment variables tools need to start
(PATH, the user's folders, temp), never the app's keys or tokens.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from .. import claude_code, hook_risks, runner
from .hook_fixes import HookFixes
from .hooks import fingerprint
from .protocol import ApiError

MAX_SECONDS = 60
MAX_OUTPUT = 2000
NOT_RUN = ("runs_downloaded_code", "deletes_files", "secret_in_command")
FILE_TOOLS = ("Write", "Edit", "MultiEdit", "Read", "NotebookEdit")
TOOL_EVENTS = ("PreToolUse", "PostToolUse", "PostToolUseFailure", "PermissionRequest")
SAMPLES = {".cs": "class  Sample { }\n", ".ts": "const  x = {a:1}\n", ".tsx": "export const X = ()=> <div/>\n",
           ".js": "const  x = {a:1}\n", ".py": "x=1\n", ".json": '{"a":1}\n', ".md": "# Sample\n"}
KEEP_ENV = {k.upper() for k in (
    "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE", "TEMP", "TMP", "TMPDIR", "HOME",
    "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "USERNAME", "USER", "LOGNAME", "USERDOMAIN", "COMPUTERNAME", "APPDATA",
    "LOCALAPPDATA", "PROGRAMDATA", "ALLUSERSPROFILE", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432",
    "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432", "PSMODULEPATH", "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE", "OS", "LANG", "LC_ALL", "SHELL", "DOTNET_ROOT", "NVM_HOME", "NVM_SYMLINK")}
_RULE = re.compile(r"^\s*([A-Za-z][\w-]*)\((.*)\)\s*$")
_EXTENSION = re.compile(r"(\.[A-Za-z0-9]+)$")


CLAUDE = "claude"        # the fix to try is Claude's proposal, not the free ones


class HookTry:
    def __init__(self, fixes: HookFixes, claude=None) -> None:
        self.fixes = fixes
        self.claude = claude    # HookClaudeFix: proposed(id, version)

    def trial(self, hook_id: str, version: str, codes: list, options: dict) -> dict:
        row, hook, matcher = self._as_fixed(hook_id, version, codes, options)
        _refuse(row, hook)
        if row["scope"] != "user" and not (row.get("project") and
                                           claude_code.trusted(self.fixes.hooks.home, Path(row["project"]))):
            raise ApiError("This project isn't trusted in Claude Code yet, so Claude Code doesn't run its hooks, and "
                           "skillcheck won't either. Open the project in Claude Code and trust it first.")
        folder = Path(tempfile.mkdtemp(prefix="skillcheck-try-"))
        try:
            tool, tool_input, sample = _sample(row["event"], matcher, hook, folder)
            project = Path(row["project"]) if row.get("project") and row["scope"] != "user" else folder
            before = sample.read_bytes() if sample else None
            stdin = {"session_id": "skillcheck-try", "transcript_path": "", "cwd": str(project),
                     "hook_event_name": row["event"],
                     **({"tool_name": tool, "tool_input": tool_input} if row["event"] in TOOL_EVENTS else {})}
            res = runner.stream(_command(hook, project), input_text=json.dumps(stdin), timeout=limit(hook),
                                cwd=str(project), env=_environment(project), shims=False)
            if res.rc == -3:
                raise ApiError(res.stderr)
            output = hook_risks.masked("\n".join(t for t in (res.stdout.strip(), res.stderr.strip()) if t))
            return {"exit_code": res.rc, "seconds": round(res.duration, 1), "timed_out": res.timed_out,
                    "changed": bool(sample) and sample.read_bytes() != before,
                    "output": output[-MAX_OUTPUT:], "sample": f"a made-up {sample.name}" if sample else ""}
        finally:
            runner.remove_tree(folder)

    def _as_fixed(self, hook_id: str, version: str, codes: list, options: dict) -> tuple[dict, dict, str]:
        """The hook's row, the hook as the fixes would leave it, and its group's matcher then."""
        if codes == [CLAUDE] and self.claude is not None:
            ctx, proposal, _, new = self.claude.proposed(hook_id, version)
            if proposal["script"] is not None:
                raise ApiError("Claude's fix changes the script too, and a trial would run the old one. Apply it, "
                               "and use Undo if it misbehaves.")
            group = new[ctx["row"]["group"]]
            return ctx["row"], group["hooks"][ctx["row"]["index"]], str(group.get("matcher") or "")
        if codes:
            row, _, new = self.fixes._fixed(hook_id, version, codes, options, need_yours=False)
            group = new[row["group"]]
            return row, group["hooks"][row["index"]], str(group.get("matcher") or "")
        entry = self.fixes.hooks.source(hook_id)
        if fingerprint(entry["hook"]) != version:
            raise ApiError("That hook was changed outside skillcheck since the page was read. Look at it again.")
        return entry["row"], entry["hook"], entry["row"]["matcher"]


def limit(hook: dict) -> int:
    t = hook.get("timeout")
    return min(t, MAX_SECONDS) if isinstance(t, int) and not isinstance(t, bool) and t > 0 else MAX_SECONDS


def git_bash() -> str | None:
    """Git Bash, which Claude Code runs a one-line hook with on Windows (never WSL's bash.exe)."""
    if os.name != "nt":
        return shutil.which("bash") or "/bin/sh"
    git = shutil.which("git")
    candidates = [Path(git).resolve().parent.parent / "bin" / "bash.exe"] if git else []
    candidates += [Path(os.environ.get(v, "")) / "Git" / "bin" / "bash.exe" for v in ("ProgramFiles", "ProgramW6432")
                   if os.environ.get(v)]
    return next((str(c) for c in candidates if c.is_file()), None)


def _refuse(row: dict, hook: dict) -> None:
    if row["scope"] in ("plugin", "managed"):
        raise ApiError("Hooks from plugins and managed settings aren't run here: skillcheck doesn't change them.")
    if str(hook.get("type", "command")) != "command":
        raise ApiError("Only command hooks can be tried here. A prompt or agent hook asks a model each time.")
    command = hook_risks.command_line(hook)
    risky = [n["text"] for n in hook_risks.notes(row["event"], "x", command, Path.home()) if n["code"] in NOT_RUN]
    if risky:
        raise ApiError("This hook isn't run here: " + risky[0])


def _sample(event: str, matcher: str, hook: dict, folder: Path) -> tuple[str, dict, Path | None]:
    """The tool the hook is told about, its input, and the made-up file it names (None if it names none)."""
    rule = _RULE.match(str(hook.get("if") or "")) or _RULE.match(matcher)
    plain = re.split(r"\s*[|,]\s*", matcher.strip())[0] if re.fullmatch(r"[\w\s|,-]+", matcher.strip()) else ""
    tool = rule.group(1) if rule else (plain or "Write")
    inner = rule.group(2) if rule else ""
    if tool == "Bash":
        return tool, {"command": inner.rstrip("*").strip() or "echo hello"}, None
    if tool not in FILE_TOOLS or event not in TOOL_EVENTS:
        return tool, {}, None
    ext = _EXTENSION.search(inner)
    sample = folder / f"sample{ext.group(1) if ext else '.txt'}"
    sample.write_text(SAMPLES.get(sample.suffix, "hello\n"), encoding="utf-8")
    return tool, {"file_path": str(sample)}, sample


def _environment(project: Path) -> dict:
    """Changes to the engine's environment for the hook: every variable not in KEEP_ENV removed (None)."""
    gone = {k: None for k in os.environ if k.upper() not in KEEP_ENV}
    return {**gone, "CLAUDE_PROJECT_DIR": str(project)}


def _command(hook: dict, project: Path) -> list[str]:
    if hook_risks.exec_form(hook):
        put = lambda s: str(s).replace("${CLAUDE_PROJECT_DIR}", str(project))  # noqa: E731
        return [put(hook.get("command", "")), *(put(a) for a in hook["args"])]
    bash = git_bash()
    if not bash:
        raise ApiError("This hook is one shell line, which Claude Code runs in Git Bash, and Git Bash wasn't found.")
    return [bash, "-c", str(hook.get("command", ""))]
