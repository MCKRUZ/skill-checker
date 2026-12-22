"""Fixes for the hook slips in `hook_slips` that have one right answer, so they need no AI:

- a timeout written in milliseconds becomes seconds;
- a matcher written like a permission rule becomes the tool's name, and the rule moves into each hook's `if` field
  (Claude Code's docs: `if` holds one permission rule, so "also for Edit" is a second handler with its own `if`);
- a command that passes `$CLAUDE_FILE_PATH` (never set) becomes PowerShell that reads the path from the hook's
  input JSON (`tool_input.file_path`) and runs the same command with it. Only plain commands get this; anything
  with pipes, `&&`, quotes or other variables needs Claude.

A fix is always worked out again from the file as it is now: the page only names which fixes to make. Writes go
through the hooks page's change log, so each one can be undone. Plugin and managed hooks are shown their fixes but
never changed (a plugin update would undo it), and a hook holding a key isn't changed here.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Callable

from .. import hook_risks, hook_slips
from .hooks import SECTION, Hooks, _event, _matcher, fingerprint
from .protocol import ApiError

ORDER = ("matcher_rule", "unset_variable", "ms_timeout")
PARTNER = {"Write": "Edit", "Edit": "Write"}
# When a tool event's hook runs, in words: the fix's sentence must not say "after" for a hook that runs before.
WHEN = {"PreToolUse": "before {tool}", "PostToolUse": "after {tool}", "PostToolUseFailure": "after {tool} fails",
        "PermissionRequest": "when {tool} asks for permission"}
_FILE_VAR = re.compile(r"""^"?\$(?:\{CLAUDE_FILE_PATH\}|CLAUDE_FILE_PATH)"?$""")
_PLAIN_WORD = re.compile(r"^[\w@./\\:=+,-]+$")
_POWERSHELL = ("$p = ([Console]::In.ReadToEnd() | ConvertFrom-Json).tool_input.file_path; if (-not $p) { exit 0 }; "
               "if ($env:CLAUDE_PROJECT_DIR) { Set-Location -LiteralPath $env:CLAUDE_PROJECT_DIR }; "
               "{command}; exit $LASTEXITCODE")


class HookFixes:
    def __init__(self, hooks: Hooks, pwsh_found: Callable[[], bool] = lambda: shutil.which("pwsh") is not None):
        self.hooks = hooks
        self.pwsh_found = pwsh_found

    def fixes(self, hook_id: str) -> dict:
        """The fixes on offer for one hook, and whether skillcheck may make them (`why_not` says why not)."""
        entry = self.hooks.source(hook_id)
        row, hook = entry["row"], entry["hook"]
        return {"id": hook_id, "version": row["version"], "fixable": not _why_not(row, hook),
                "why_not": _why_not(row, hook), "fixes": offered(row["event"], row["matcher"], hook,
                                                                 self.pwsh_found())}

    def preview(self, hook_id: str, version: str, codes: list, options: dict) -> dict:
        """The event's settings before and after the fixes, keys masked. Writes nothing."""
        row, groups, new = self._fixed(hook_id, version, codes, options, need_yours=False)
        return {"before": _shown(groups[row["group"]]), "after": _shown(new[row["group"]])}

    def apply(self, hook_id: str, version: str, codes: list, options: dict) -> dict:
        row, groups, new = self._fixed(hook_id, version, codes, options, need_yours=True)
        path, project = self.hooks._yours(row["file"])
        text = f"Fixed a {row['event']} hook"
        change = self.hooks.log.write(SECTION, row["event"], path, project, new, groups, [text])
        return {"change_id": change["id"], "text": text}

    def _fixed(self, hook_id: str, version: str, codes: list, options: dict, need_yours: bool) -> tuple:
        entry = self.hooks.source(hook_id)
        row, hook = entry["row"], entry["hook"]
        if fingerprint(hook) != version:
            raise ApiError("That hook was changed outside skillcheck since the page was read, so nothing was "
                           "changed. Look at it again.")
        why = _why_not(row, hook)
        if need_yours and why:
            raise ApiError(why)
        wanted = {str(c) for c in codes} if isinstance(codes, list) else set()
        on_offer = {f["code"] for f in offered(row["event"], row["matcher"], hook, self.pwsh_found())}
        if not wanted or not wanted <= on_offer:
            raise ApiError("That fix isn't on offer for this hook any more. Look at it again.")
        groups = _event(_path(row), row["event"])
        also = bool(options.get("also")) if isinstance(options, dict) else False
        return row, groups, fixed(groups, row["group"], row["index"], row["event"], wanted, also)


# ---------------------------------------------------------------------- the fixes themselves (pure)
def offered(event: str, matcher: str, hook: dict, pwsh: bool) -> list[dict]:
    """[{code, text, change, also?}] for each slip that has a fix needing no AI, in ORDER."""
    out = []
    for slip in hook_slips.slips(event, matcher, hook):
        code = slip["code"]
        if code == "matcher_rule" and "if" not in hook:
            tool, rule = hook_slips.matcher_rule(event, matcher)
            when = WHEN[event].format(tool=tool)
            fix = {**slip, "change": f"Match the {tool} tool and move {rule} into the hook's if field, so it runs "
                                     f"{when} on what the rule names."}
            if tool in PARTNER:
                fix["also"] = {"tool": PARTNER[tool], "rule": PARTNER[tool] + rule[len(tool):]}
            out.append(fix)
        elif code == "unset_variable" and pwsh and _plain_words(hook) is not None:
            out.append({**slip, "change": "Read the file's path from the hook's input instead, running the same "
                                          "command through PowerShell."})
        elif code == "ms_timeout":
            seconds = hook_slips.meant_seconds(hook["timeout"])
            out.append({**slip, "change": f"Set its timeout to {seconds} seconds."})
    return sorted(out, key=lambda f: ORDER.index(f["code"]))


def fixed(groups: list, gi: int, hi: int, event: str, codes: set, also: bool) -> list:
    """The event's groups with the fixes made to hook `hi` of group `gi` (the matcher fix: to its whole group)."""
    group = groups[gi]
    hooks = list(group["hooks"])
    hook = dict(hooks[hi])
    if "ms_timeout" in codes:
        hook["timeout"] = hook_slips.meant_seconds(hook["timeout"])
    if "unset_variable" in codes:
        hook = _reads_input(hook)
    hooks[hi] = hook
    new = {**group, "hooks": hooks}
    if "matcher_rule" in codes:
        new = _rule_in_if(new, event, also)
    return [new if i == gi else g for i, g in enumerate(groups)]


def _rule_in_if(group: dict, event: str, also: bool) -> dict:
    tool, rule = hook_slips.matcher_rule(event, _matcher(group))
    hooks = [{**h, "if": rule} for h in group["hooks"]]
    if also and tool in PARTNER:
        other = PARTNER[tool]
        hooks += [{**h, "if": other + rule[len(tool):]} for h in group["hooks"]]
        return {**group, "matcher": f"{tool}|{other}", "hooks": hooks}
    return {**group, "matcher": tool, "hooks": hooks}


def _plain_words(hook: dict) -> list[str] | None:
    """The command's words with the file variable as "$p", if it's a plain shell command; else None."""
    if hook_risks.exec_form(hook) or str(hook.get("type", "command")) != "command":
        return None
    words = str(hook.get("command", "")).split()
    out, seen = [], False
    for w in words:
        if _FILE_VAR.match(w):
            out.append("$p")
            seen = True
        elif _PLAIN_WORD.match(w):
            out.append(w)
        else:
            return None
    if not seen or not out or out[0] == "$p":
        return None
    if out[0] == "npx" and not any(w in ("--no", "-y", "--yes", "--") for w in out[1:3]):
        out = ["npx", "--no", "--", *out[1:]]
    return out


def _reads_input(hook: dict) -> dict:
    script = _POWERSHELL.replace("{command}", " ".join(_plain_words(hook) or []))
    rest = {k: v for k, v in hook.items() if k not in ("type", "command", "args")}
    return {"type": "command", "command": "pwsh", "args": ["-NoProfile", "-NonInteractive", "-Command", script],
            **rest}


def _why_not(row: dict, hook: dict) -> str:
    if row["scope"] == "plugin":
        return (f"It comes from the plugin {row.get('plugin') or ''}, and a plugin update would undo a change made "
                "here. Turn it off here, or make the change in the plugin itself.")
    if row["scope"] == "managed":
        return "It comes from your organization's managed settings, which skillcheck doesn't change."
    command = hook_risks.command_line(hook) if str(hook.get("type", "command")) == "command" else ""
    if hook_risks.has_secret(command):
        return "Its command holds a key or password, so it isn't changed here. Move the key into an environment " \
               "variable first."
    return ""


def _path(row: dict) -> Path:
    return Path(row["file"])


def _shown(group: dict) -> str:
    hooks = [{**h, **({"command": hook_risks.masked(str(h["command"]))} if "command" in h else {}),
              **({"args": [hook_risks.masked(str(a)) for a in h["args"]]} if isinstance(h.get("args"), list) else {})}
             for h in group.get("hooks", []) if isinstance(h, dict)]
    return json.dumps({**group, "hooks": hooks}, indent=2, ensure_ascii=False)
