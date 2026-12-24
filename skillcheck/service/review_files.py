"""Instruction files Review with Claude covers besides CLAUDE.md and rules (which the Memory & rules page lists):

  * files a hook sends Claude: a hook's command, or the script it runs, names a .md file by its full path
    (how-to-respond.md, sent with every message by a UserPromptSubmit hook). Bare names such as CLAUDE.md are not
    followed: a script may name one for some other reason, and which folder it means is unknown. Only files in the
    reviewed set's own folder count, ~/.claude for yours (not its projects folder, which holds session logs and
    Claude's notes) and the project's folder for a project, so a project's settings can never put one of your other
    files under review; your own are context there. A script naming a file it only writes can still bring one in:
    the review shows each file, and nothing changes without a decision.
  * agent files: every .md under an agents folder (yours: ~/.claude/agents; a project's: .claude/agents). Claude
    Code lists each agent's name and description in every session and reads the rest when it starts the agent.

Neither kind is on the Memory & rules page, so applying a review's change to one is saved here, through the same
guarded writer (backup, undo); an agent file must keep the name and description at its top."""
from __future__ import annotations

import re
from pathlib import Path

from .. import hook_risks, switches
from ..targets import parse_frontmatter
from ..text_files import TextFileError
from . import memory as mem
from .review_pieces import ReviewFile

HOOKED, AGENT = "hooked", "agent"
HOOKED_LOADS = "every message (a hook adds it)"
AGENT_LOADS = "when Claude starts this agent (its name and description are listed every session)"
MAX_SCRIPT_BYTES = 500_000
_SCRIPT = re.compile(r"\.(?:py|ps1|psm1|js|mjs|cjs|ts|sh|bash|cmd|bat)$", re.I)
_QUOTED_PATH = re.compile(r"""["'`]((?:[A-Za-z]:|~|\$HOME|/[A-Za-z](?=/))[\\/][^"'`\n]+?)["'`]""")
_BARE_PATH = re.compile(r"""(?<![\w"'`])((?:[A-Za-z]:|~|\$HOME|/[A-Za-z](?=/))[\\/][^\s"'`<>|;,()]+)""")


def _paths(text: str, home: Path) -> list[Path]:
    """Every full path written in the text, quoted or not, as this machine spells it."""
    out = []
    for raw in [*_QUOTED_PATH.findall(text), *_BARE_PATH.findall(text)]:
        raw = raw.replace("\\", "/")
        if raw.startswith(("~/", "$HOME/")):
            raw = home.as_posix() + raw[raw.index("/"):]
        elif re.match(r"^/[A-Za-z]/", raw):            # Git Bash's /c/Users/... for C:/Users/...
            raw = f"{raw[1].upper()}:{raw[2:]}"
        out.append(Path(raw))
    return out


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
        return True
    except (ValueError, OSError):
        return False


def _commands(settings_files: list[Path]) -> list[str]:
    """Every command hook's whole command line in these settings files (exec form included)."""
    out = []
    for file in settings_files:
        try:
            hooks = switches.read(file).get("hooks")
        except switches.SettingsError:
            continue
        groups = [g for gs in (hooks.values() if isinstance(hooks, dict) else []) if isinstance(gs, list) for g in gs]
        out += [hook_risks.command_line(h) for g in groups if isinstance(g, dict) for h in g.get("hooks", [])
                if isinstance(h, dict) and isinstance(h.get("command"), str)]
    return out


def hooked(settings_files: list[Path], home: Path, roots: list[Path]) -> list[Path]:
    """The .md files in these folders that these settings' hooks name, each once, in the order found; the scripts
    read for names are those in these folders or the home folder."""
    found: dict[str, Path] = {}

    def within(path: Path) -> bool:
        return any(_inside(path, root) for root in roots)

    def script(path: Path) -> bool:
        return bool(_SCRIPT.search(path.name)) and (within(path) or _inside(path, home)) and path.is_file() \
            and path.stat().st_size <= MAX_SCRIPT_BYTES
    for command in _commands(settings_files):
        for path in _paths(command, home):
            for named in [path, *(_paths(mem._text(path), home) if script(path) else [])]:
                if named.suffix.lower() == ".md" and named.is_file() and within(named):
                    found.setdefault(mem._key(named), named)
    return list(found.values())


def agents(folder: Path) -> list[Path]:
    """Agent files in the folder; one that is a link to somewhere else is left out, since applying would write
    there."""
    found = [p for p in folder.glob("**/*.md") if p.is_file() and _inside(p, folder)] if folder.is_dir() else []
    return sorted(found, key=lambda p: p.relative_to(folder).as_posix().casefold())


def agent_problem(text: str) -> str:
    """Why Claude Code would stop offering the agent, or '' when its top still names and describes it."""
    meta, _ = parse_frontmatter(text)
    if not all(isinstance(meta.get(k), str) and meta[k].strip() for k in ("name", "description")):
        return "the --- block at its top would lose the agent's name or description, and Claude Code would stop " \
               "offering that agent"
    return ""


def files(home: Path, project: Path | None, listed: set[str]) -> list[ReviewFile]:
    """The scope's own files of these kinds, under review, and for a project the files your own hooks send, as
    context. `listed` holds the keys of files already in the review; none is added twice."""
    claude = home / ".claude"

    def yours(p: Path) -> bool:
        return _inside(p, claude) and not _inside(p, claude / "projects")
    user_hooked = [p for p in hooked([switches.user_file(home)], home, [claude]) if yours(p)]
    if project:
        named = hooked(switches.project_files(project), home, [project, claude])
        own = [(p, HOOKED) for p in named if _inside(p, project)]
        own += [(p, AGENT) for p in agents(project / ".claude" / "agents")]
        context = [(p, HOOKED) for p in user_hooked + [p for p in named if yours(p)]]
    else:
        own = [(p, HOOKED) for p in user_hooked] + [(p, AGENT) for p in agents(claude / "agents")]
        context = []

    def name(path: Path, prefix: str) -> str:
        for base, pre in ((project, ""), (claude, prefix), (home, prefix + "~/")):
            if base and _inside(path, base):
                return pre + path.resolve().relative_to(base.resolve()).as_posix()
        return path.name
    out: list[ReviewFile] = []
    for group, under_review, prefix in ((own, True, ""), (context, False, "yours/")):
        for path, kind in group:
            if mem._key(path) not in listed:
                listed = listed | {mem._key(path)}
                out.append(ReviewFile(name(path, prefix), str(path), mem._text(path),
                                      HOOKED_LOADS if kind == HOOKED else AGENT_LOADS, under_review, kind))
    return out


def save(memory: mem.Memory, kind: str, label: str, path: str, text: str) -> dict:
    """Write a review's change to one file: CLAUDE.md and rules through the Memory & rules page's writer, the
    others through the same guarded writer directly."""
    version = memory.changes.open(Path(path))["version"]
    if kind not in (HOOKED, AGENT):
        return memory.save(path, text, version)

    def check(new_text: str) -> None:
        problem = agent_problem(new_text) if kind == AGENT else ""
        if problem:
            raise TextFileError(f"Not applied to {label}: {problem}.")
    return memory.changes.save(mem.KIND, label, Path(path), text, version, check)
