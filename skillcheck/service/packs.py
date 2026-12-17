"""Skill packs: skills a skill-pack installer (the `skills` command from npm) put on this machine, and removing
them through that same installer, with a backup first, a check after, and a way to put them back.

The installer keeps one shared copy of each skill in ~/.agents/skills, which many AI tools read, a shortcut to it
in ~/.claude/skills for Claude Code, and its record in ~/.agents/.skill-lock.json. Removing goes through the
installer so its record stays right, and it removes the skill for every tool: tried in a sandbox, the installer's
own "this tool only" removal deleted the shared copy and the record too. Keeping a skill for other tools while
Claude Code stops loading it is what setting it aside does (see reorg.py).

Nothing the page sends is trusted: names and the repo must match the installer's record and a plain pattern before
any program runs, and the installer is a fixed version, so a new release never runs unchosen."""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Callable

from .. import runner
from ..runner import ProcResult, remove_tree
from .protocol import ApiError
from .store import Store, new_id, now

INSTALLER = "skills@1.11.0"
TIMEOUT = 240
PLAIN = re.compile(r"^[A-Za-z0-9._-]+$")
REPO = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
NO_NODE = ("Node isn't installed, so the skill installer can't run. Install Node from nodejs.org, then try again. "
           "Nothing was changed.")

Run = Callable[..., ProcResult]


class Packs:
    def __init__(self, store: Store, user_home: Path, app_home: Path, run: Run = runner.run,
                 npx: Callable[[], str | None] = lambda: runner.which("npx")) -> None:
        self.store = store
        self.lock_file = user_home / ".agents" / ".skill-lock.json"
        self.copies = user_home / ".agents" / "skills"
        self.shortcuts = user_home / ".claude" / "skills"
        self.backups = app_home / "backups" / "packs"
        self.cwd = app_home
        self.run = run
        self.npx = npx

    # ------------------------------------------------------------------ reading
    def _lock(self) -> dict:
        try:
            data = json.loads(self.lock_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _entries(self) -> dict[str, dict]:
        skills = self._lock().get("skills")
        return {k: v for k, v in skills.items() if isinstance(v, dict)} if isinstance(skills, dict) else {}

    def list(self) -> dict:
        """Every pack the installer has a record of, each skill with whether it is on disk, whether Claude Code
        loads it, and how often it ran; and the removals that can still be put back."""
        runs = {r["name"].lstrip("/"): r["n"] for r in
                self.store.all("SELECT name, COUNT(*) AS n FROM usage_events GROUP BY name")}
        packs: dict[str, list[dict]] = {}
        for name, entry in sorted(self._entries().items()):
            repo = entry.get("source")
            if isinstance(repo, str) and repo:
                packs.setdefault(repo, []).append({"name": name, "copy": (self.copies / name).is_dir(),
                                                   "in_claude": (self.shortcuts / name / "SKILL.md").is_file(),
                                                   "runs": runs.get(name, 0)})
        removed = self.store.all("SELECT * FROM pack_changes WHERE put_back_at IS NULL ORDER BY at DESC")
        return {"installer_ready": bool(self.npx()), "installer": INSTALLER,
                "packs": [{"repo": r, "skills": s} for r, s in sorted(packs.items(), key=lambda p: p[0].lower())],
                "removed": [_change(c) for c in removed]}

    def _left(self, name: str) -> list[str]:
        """What is still there of a skill the installer was asked to remove."""
        parts = []
        if (self.copies / name).exists():
            parts.append("its copy")
        if runner.is_link(self.shortcuts / name) or (self.shortcuts / name).exists():
            parts.append("Claude Code's shortcut")
        if name in self._entries():
            parts.append("the installer's record")
        return parts

    # ------------------------------------------------------------------ removing
    def checked(self, repo: object, names: object) -> tuple[str, list[str]]:
        if not isinstance(repo, str) or not REPO.match(repo):
            raise ApiError("That isn't a skill pack's name (owner/repo)")
        if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
            raise ApiError("Choose at least one skill to remove")
        if len(set(names)) != len(names):
            raise ApiError("A skill is named twice")
        entries = self._entries()
        for n in names:
            if not PLAIN.match(n) or entries.get(n, {}).get("source") != repo:
                raise ApiError(f"{n[:80]!r} isn't a skill from {repo}, by the installer's record")
        return repo, names

    def remove(self, job, repo: object, names: object) -> dict:
        repo, names = self.checked(repo, names)
        npx = self.npx()
        if not npx:
            raise ApiError(NO_NODE)
        change_id = new_id("pack")
        backup = self._back_up(change_id, names)
        # Put back must give Claude Code back only what it loaded, whatever tools the installer last used
        loaded = [n for n in names if (self.shortcuts / n / "SKILL.md").is_file()]
        agents = [a for a in self._lock().get("lastSelectedAgents") or [] if isinstance(a, str)]
        job.step(f"Removing {len(names)} skill(s) from {repo} with the skill installer")
        result = self.run([npx, "-y", INSTALLER, "remove", "-g", "-y", *names], timeout=TIMEOUT, cwd=str(self.cwd))
        left = [{"name": n, "parts": self._left(n)} for n in names]
        removed = [x["name"] for x in left if not x["parts"]]
        error = _failure(result)
        if not removed:
            remove_tree(backup)
            raise ApiError(error or "The skill installer finished but removed nothing. Nothing was changed.")
        self.store.insert("pack_changes", {"id": change_id, "repo": repo, "names": removed, "agents": agents,
                                           "claude": [n for n in loaded if n in removed], "backup": str(backup),
                                           "at": now()})
        job.step(f"Removed {len(removed)} of {len(names)} skill(s)")
        return {"change_id": change_id, "removed": removed, "left": [x for x in left if x["parts"]],
                "backup": str(backup), "error": error}

    def _back_up(self, change_id: str, names: list[str]) -> Path:
        """A copy of each skill and of the installer's record of it, kept whatever happens next."""
        folder = self.backups / change_id
        folder.mkdir(parents=True)
        for n in names:
            if (self.copies / n).is_dir():
                shutil.copytree(self.copies / n, folder / n, symlinks=True)
        entries = self._entries()
        (folder / "lock-entries.json").write_text(json.dumps({"skills": {n: entries[n] for n in names}}, indent=2),
                                                  encoding="utf-8")
        return folder

    # ------------------------------------------------------------------ putting back
    def put_back(self, job, change_id: object) -> dict:
        row = self.store.one("SELECT * FROM pack_changes WHERE id = ?", change_id) if isinstance(change_id, str) \
            else None
        if not row:
            raise ApiError("That removal isn't known")
        if row["put_back_at"]:
            raise ApiError("Those skills were already put back")
        names, agents, repo = row["names"] or [], row["agents"] or [], row["repo"]
        if not REPO.match(repo) or not all(PLAIN.match(x) for x in [*names, *agents]):
            raise ApiError("The saved removal has a name the installer can't be given safely; nothing was run")
        npx = self.npx()
        if not npx:
            raise ApiError(NO_NODE)
        job.step(f"Reinstalling {len(names)} skill(s) from {repo} with the skill installer")
        claude = set(row["claude"] or [])
        others = [a for a in agents if a != "claude-code"]
        errors = []
        for group, tools in (([n for n in names if n in claude], [*others, "claude-code"]),
                             ([n for n in names if n not in claude], others)):
            if not group:
                continue
            if not tools:
                errors.append(f"No AI tool was recorded for {', '.join(group)}, so nothing could be put back for it.")
                continue
            cmd = [npx, "-y", INSTALLER, "add", repo, *[a for n in group for a in ("--skill", n)], "-g",
                   *[a for t in tools for a in ("-a", t)], "-y"]
            errors.append(_failure(self.run(cmd, timeout=TIMEOUT, cwd=str(self.cwd))))
        error = " ".join(e for e in errors if e)
        back = [n for n in names if self._back(n, n in claude)]
        missing = [n for n in names if n not in back]
        if not back:
            raise ApiError(error or "The skill installer finished but put nothing back.")
        if not missing:
            self.store.update("pack_changes", row["id"], {"put_back_at": now()})
        return {"back": back, "missing": missing, "error": error}

    def _back(self, name: str, for_claude: bool) -> bool:
        """Back as it was: Claude Code loads it if it did before, otherwise its shared copy is there. (Named for
        Claude Code alone, the installer puts a skill straight into Claude Code's folder, with no shared copy.)"""
        if name not in self._entries():
            return False
        return (self.shortcuts / name / "SKILL.md").is_file() if for_claude else (self.copies / name).is_dir()


def _change(row: dict) -> dict:
    return {"id": row["id"], "repo": row["repo"], "names": row["names"] or [], "agents": row["agents"] or [],
            "backup": row["backup"], "at": row["at"]}


def _failure(result: ProcResult) -> str:
    """What went wrong with an installer run, in words; '' when it ran cleanly."""
    if result.timed_out:
        return f"The skill installer timed out after {TIMEOUT // 60} minutes."
    if result.rc == 0:
        return ""
    lines = [ANSI.sub("", x).strip(" │◇◆●└") for x in (result.stderr + "\n" + result.stdout).splitlines()]
    last = next((x for x in reversed(lines) if x.strip()), "")
    return f"The skill installer stopped with an error: {last[:300]}" if last else \
        f"The skill installer stopped with an error (code {result.rc})."
