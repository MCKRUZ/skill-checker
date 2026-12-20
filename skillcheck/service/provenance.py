"""Who made each skill Claude Code loads: you, or someone it was downloaded from.

Local records decide first, in this order: a label set by hand, the plugin it came with, the skill installer's
record (a skill pack), skillcheck's own install, and a git copy (its remote's owner against your GitHub names).
Only a skill none of those explains is looked up, in a background job: its name is sent to the public skills
directory (skills.sh), and each listed copy's SKILL.md is read from GitHub and compared with yours. Anything that
can't be reached leaves the skill "not checked yet", never "made by you".
"""
from __future__ import annotations

import difflib
import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from ..claude_code import SOURCE
from ..targets import parse_frontmatter
from .discover import search_skills_sh
from .protocol import ApiError
from .settings import Settings
from .store import Store, now

KINDS = ("made", "downloaded", "probably", "unchecked", "unknown")
HAND_KINDS = ("made", "downloaded")
LOOKED_UP = ("own", "link", "project_link", "project")   # the ones no installer or plugin vouches for
DESCRIPTION_ALIKE = 0.5
LINES_SHARED = 0.3
MAX_CANDIDATES = 4
MAX_COPIES = 6
GITHUB = re.compile(r"github\.com[:/]+([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", re.I)
NO_COPY = ("No copy found in the public skills directory. It could still come from somewhere the directory "
           "doesn't list.")


class Unreachable(Exception):
    """The directory or GitHub couldn't be read for this skill."""


class RateLimited(Unreachable):
    """GitHub's hourly limit for reading without a login is used up, until `until` (seconds since the epoch)."""

    def __init__(self, message: str, until: float | None = None) -> None:
        super().__init__(message)
        self.until = until if until else time.time() + 3600


# ---------------------------------------------------------------------------------------------- git, read from disk
def _inside(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip("\\/") + os.sep)


def _config_value(text: str, section: str, key: str) -> str:
    """The first `key = value` under `[section]` in a git config file."""
    current = ""
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("["):
            current = line.strip("[]").strip()
        elif current == section and "=" in line:
            k, v = line.split("=", 1)
            if k.strip().lower() == key:
                return v.strip().strip('"')
    return ""


def _git_dir(root: Path) -> Path:
    """Where a repo keeps its config: .git, or what a .git file (a worktree or submodule) points to."""
    dot = root / ".git"
    if dot.is_dir():
        return dot
    target = dot.read_text(encoding="utf-8", errors="replace").strip().removeprefix("gitdir:").strip()
    gitdir = (root / target).resolve()
    common = gitdir / "commondir"
    return (gitdir / common.read_text(encoding="utf-8").strip()).resolve() if common.is_file() else gitdir


def git_remote(folder: Path, holder: Path) -> str | None:
    """The origin address of the git repo a skill's real folder sits in. A repo that also holds the folder the skill
    is listed in (a versioned ~/.claude, or a project) says nothing about where this one skill came from."""
    real, held = os.path.normcase(os.path.realpath(folder)), os.path.normcase(os.path.realpath(holder))
    p = Path(real)
    while not (p / ".git").exists():
        if p.parent == p:
            return None
        p = p.parent
    if _inside(held, os.path.normcase(str(p))):
        return None
    try:
        text = (_git_dir(p) / "config").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return _config_value(text, 'remote "origin"', "url") or None


def git_user_name(home: Path) -> str:
    for f in (home / ".gitconfig", home / ".config" / "git" / "config"):
        try:
            name = _config_value(f.read_text(encoding="utf-8", errors="replace"), "user", "name")
        except OSError:
            continue
        if name:
            return name
    return ""


# ---------------------------------------------------------------------------------------------- comparing copies
def _description(text: str) -> str:
    try:
        fm, _ = parse_frontmatter(text)
    except Exception:       # a malformed copy compares as having no description
        fm = {}
    return " ".join(str(fm.get("description") or "").lower().split())[:300]


def _lines(text: str) -> set[str]:
    return {line.strip() for line in text.splitlines() if len(line.strip()) > 25}


def alike(mine: str, theirs: str) -> tuple[float, float]:
    """How alike the two descriptions are, and the share of your longer lines that the other copy has too."""
    a, b = _description(mine), _description(theirs)
    desc = difflib.SequenceMatcher(None, a, b).ratio() if a and b else 0.0
    lines = _lines(mine)
    return desc, (len(lines & _lines(theirs)) / len(lines) if lines else 0.0)


# ---------------------------------------------------------------------------------------------- the network
def _open(url: str, accept: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "skillcheck", "Accept": accept})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code == 429 or (e.code == 403 and e.headers.get("X-RateLimit-Remaining") == "0"):
            reset = e.headers.get("X-RateLimit-Reset") or ""
            raise RateLimited("GitHub's hourly limit for reading without a login is used up",
                              float(reset) if reset.isdigit() else None) from e
        raise Unreachable(f"HTTP {e.code}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise Unreachable(str(e)) from e


def github_tree(repo: str) -> list[dict]:
    data = json.loads(_open(f"https://api.github.com/repos/{repo}/git/trees/HEAD?recursive=1",
                            "application/vnd.github+json"))
    return [t for t in data.get("tree", []) if isinstance(t, dict) and t.get("type") == "blob"]


def github_text(repo: str, path: str) -> str:
    return _open(f"https://raw.githubusercontent.com/{repo}/HEAD/{path}", "text/plain").decode("utf-8", "replace")


def directory_search(query: str, limit: int = 40) -> list[dict]:
    try:
        return search_skills_sh(query, limit)
    except ApiError as e:
        raise Unreachable(str(e)) from e


class Lookup:
    """Rule 5: the skill's name in the public skills directory, then each listed copy read from GitHub."""

    def __init__(self, search: Callable = directory_search, tree: Callable = github_tree,
                 text: Callable = github_text) -> None:
        self.search, self.text = search, text
        self._tree, self._trees = tree, {}

    def fresh(self) -> None:
        """Forget the repos read so far; a new check reads them again."""
        self._trees = {}

    def tree(self, repo: str) -> list[dict]:
        """A repo's files, read once per check: many skills list the same repo (a collection of skills)."""
        if repo not in self._trees:
            try:
                self._trees[repo] = self._tree(repo)
            except RateLimited:
                raise
            except Unreachable as e:
                self._trees[repo] = e
        found = self._trees[repo]
        if isinstance(found, Exception):
            raise found
        return found

    def __call__(self, names: set[str], mine: str, own: set[str]) -> dict:
        query = sorted(names, key=len)[0]
        found = [h for h in self.search(query) if h["skill"].lower() in names]
        candidates = list(dict.fromkeys(h["source"] for h in found))[:MAX_CANDIDATES]
        compared = []
        for repo in candidates:
            if repo.split("/")[0].lower() in own:
                return {"kind": "made", "source": repo, "url": f"https://github.com/{repo}",
                        "reason": f"You published it as {repo} in the public skills directory."}
            best = self._best(repo, names, mine)
            if best is None:
                continue
            compared.append(repo)
            if best[0] >= DESCRIPTION_ALIKE or best[1] >= LINES_SHARED:
                return {"kind": "probably", "source": repo, "url": f"https://skills.sh/{repo}",
                        "reason": f"A matching copy is published at {repo} in the public skills directory "
                                  f"({best[0]:.0%} of the description and {best[1]:.0%} of the lines match yours). "
                                  "It may be a re-published copy rather than the original."}
        if compared:
            return {"kind": "made", "source": "", "url": "",
                    "reason": f"A different skill with this name is at {compared[0]}; yours doesn't match it."}
        if candidates:
            raise Unreachable("no listed copy could be read")
        return {"kind": "made", "source": "", "url": "", "reason": NO_COPY}

    def _best(self, repo: str, names: set[str], mine: str) -> tuple[float, float] | None:
        """The closest copy in the repo, or None when the repo can't be read or holds no copy by that name."""
        try:
            entries = self.tree(repo)
        except RateLimited:
            raise
        except Unreachable:
            return None
        paths = [t["path"] for t in entries if t["path"] == "SKILL.md" or (
            t["path"].endswith("/SKILL.md") and t["path"].split("/")[-2].lower() in names)]
        shas = {t["path"]: t.get("sha", t["path"]) for t in entries}
        unique = list({shas[p]: p for p in sorted(paths, key=len)}.values())[:MAX_COPIES]
        scores = []
        for path in unique:
            try:
                scores.append(alike(mine, self.text(repo, path)))
            except RateLimited:
                raise
            except Unreachable:
                continue
        return max(scores, default=None)


# ---------------------------------------------------------------------------------------------- the labels
def _label(kind: str, reason: str, source: str = "", url: str = "", by_hand: bool = False) -> dict:
    return {"kind": kind, "source": source, "url": url, "reason": reason, "by_hand": by_hand}


class Provenance:
    def __init__(self, store: Store, settings: Settings, user_home: Path, lookup: Lookup | None = None,
                 on_set: Callable[[str], None] = lambda ref: None) -> None:
        self.store = store
        self.settings = settings
        self.home = user_home
        self.lookup = lookup or Lookup()
        self.on_set = on_set       # told which skill's label the owner set or cleared
        self.waiting_until = 0.0   # GitHub's limit is used up until then: a check sends nothing before it

    def own_names(self) -> set[str]:
        names = self.settings.get("github_names") or [git_user_name(self.home)]
        return {n.lower() for n in names if n}

    def label(self, skill: dict) -> dict:
        row = self.store.one("SELECT * FROM skill_sources WHERE id = ?", skill["ref"])
        if row and row["by_hand"]:
            return _label(row["kind"], "You set this yourself.", row["source"], row["url"], True)
        local = self._local(skill)
        if local:
            return local
        if skill.get("via") not in LOOKED_UP:
            return _label("unknown", "Synced from your Claude.ai account; skillcheck can't see who made it.")
        if row:
            return _label(row["kind"], row["reason"], row["source"], row["url"])
        return _label("unchecked", "Not checked yet against the public skills directory.")

    def surely_made(self, skill: dict) -> bool:
        """Whether there is proof the owner made this board skill. "No public copy was found" is not proof, though
        `label` calls such a skill made: it is also true of a download from anywhere the directory doesn't list."""
        row = self.store.one("SELECT * FROM skill_sources WHERE id = ?", skill["origin_ref"])
        if row and row["by_hand"]:
            return row["kind"] == "made"
        if skill["origin_type"] == "made":
            return True
        origin = skill["origin"] or {}
        if skill["origin_type"] != SOURCE or origin.get("via") not in LOOKED_UP:
            return False
        local = self._local({"via": origin["via"], "path": origin.get("path", "")})
        return bool(local) and local["kind"] == "made"

    def _local(self, skill: dict) -> dict | None:
        via = skill.get("via")
        if via == "plugin":
            plugin = skill.get("plugin", "").split("@")[0]
            return _label("downloaded", f"It came with the {plugin} plugin.", plugin)
        if via == "pack" and skill.get("repo"):
            repo = skill["repo"]
            return _label("downloaded", f"The skill installer added it from github.com/{repo}.", repo,
                          f"https://github.com/{repo}")
        installed = self._installed_from(skill)
        if installed:
            return installed
        if via not in LOOKED_UP:
            return None
        url = git_remote(Path(skill["path"]), Path(skill["path"]).parent)
        if not url:
            return None
        m = GITHUB.search(url)
        if not m:
            return _label("downloaded", f"Its folder is a copy of {url}.", url, url)
        repo = f"{m[1]}/{m[2]}"
        if m[1].lower() in self.own_names():
            return _label("made", f"Its folder is your GitHub repository {repo}.", repo, f"https://github.com/{repo}")
        return _label("downloaded", f"Its folder is a copy of github.com/{repo}.", repo, f"https://github.com/{repo}")

    def _installed_from(self, skill: dict) -> dict | None:
        install = skill.get("install") or {}
        if not install.get("id"):
            return None
        row = self.store.one("SELECT s.origin_json FROM installs i JOIN skills s ON s.id = i.skill_id "
                             "WHERE i.id = ?", install["id"])
        origin = (row or {}).get("origin") or {}
        if origin.get("type") == "github":
            repo = f"{origin.get('owner')}/{origin.get('repo')}"
            return _label("downloaded", f"skillcheck installed it from github.com/{repo}.", repo,
                          f"https://github.com/{repo}")
        if origin.get("type") == "made":
            return _label("made", "You made it in skillcheck.")
        return None

    def to_look_up(self, skills: list[dict], again: bool = False) -> list[dict]:
        """The skills only the directory can answer for: not set by hand, and (unless again) not looked up yet.
        Those with no answer yet come first, so GitHub's hourly limit is spent on them before on a re-check."""
        rows = {r["id"]: r for r in self.store.all("SELECT * FROM skill_sources")}
        todo = [s for s in skills if s.get("via") in LOOKED_UP and not self._local(s)
                and not (rows.get(s["ref"]) or {}).get("by_hand") and (again or s["ref"] not in rows)]
        return sorted(todo, key=lambda s: s["ref"] in rows)

    def check(self, job, skills: list[dict], again: bool = False) -> dict:
        todo = self.to_look_up(skills, again)
        if os.environ.get("SKILLCHECK_OFFLINE") == "1":
            job.step("Offline mode is on, so nothing was looked up")
            return {"checked": 0, "left": len(todo)}
        if time.time() < self.waiting_until:
            job.step(f"GitHub's hourly limit is used up; {len(todo)} skill(s) wait until it resets")
            return {"checked": 0, "left": len(todo), "wait_until": self._wait_until()}
        own, done = self.own_names(), 0
        copies = self._same_copies(todo)
        self.lookup.fresh()
        for i, ((names, mine), group) in enumerate(copies.items(), 1):
            job.step(f"Looking up {group[0]['name']} in the public skills directory ({i} of {len(copies)})")
            try:
                found = self.lookup(set(names), mine, own)
            except RateLimited as e:
                self.waiting_until = e.until
                job.step(f"GitHub's hourly limit is used up; {len(todo) - done} skill(s) wait until it resets")
                break
            except Unreachable:
                continue
            for s in group:
                self._save(s["ref"], found, by_hand=False)
            done += len(group)
        return {"checked": done, "left": len(todo) - done, "wait_until": self._wait_until()}

    def _wait_until(self) -> str | None:
        """When GitHub's limit resets, if it is used up now (UTC, ISO 8601)."""
        if time.time() >= self.waiting_until:
            return None
        return datetime.fromtimestamp(self.waiting_until, timezone.utc).isoformat(timespec="seconds")

    @staticmethod
    def _same_copies(skills: list[dict]) -> dict[tuple[frozenset, str], list[dict]]:
        """The skills grouped by name and SKILL.md text, so a skill copied into several projects is looked up once.
        One whose SKILL.md can't be read is left out."""
        groups: dict[tuple[frozenset, str], list[dict]] = {}
        for s in skills:
            folder = Path(s["path"])
            try:
                mine = (folder / "SKILL.md").read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            groups.setdefault((frozenset({folder.name.lower(), s["name"].lower()}), mine), []).append(s)
        return groups

    def set_by_hand(self, ref: str, kind: str, source: str = "") -> None:
        if kind not in HAND_KINDS:
            raise ApiError(f"'kind' must be one of {', '.join(HAND_KINDS)}")
        source = source.strip()
        url = f"https://github.com/{source}" if re.fullmatch(r"[\w.-]+/[\w.-]+", source) else ""
        self._save(ref, {"kind": kind, "source": source, "url": url, "reason": ""}, by_hand=True)

    def clear_by_hand(self, ref: str) -> None:
        self.store.delete("skill_sources", ref)

    def handlers(self, jobs, skills: Callable[[], list[dict]]) -> dict[str, Callable[[dict], object]]:
        """skills.check_sources starts the lookup job (again: redo earlier lookups too); skills.set_source sets a
        label by hand, or with clear: true goes back to the automatic one."""
        def check(p: dict) -> dict:
            again = p.get("again") is True
            running = [j for j in jobs.list() if j["kind"] == "skill-sources" and j["status"] == "running"]
            if running:
                return running[0]
            return jobs.start("skill-sources", "Check where skills came from", "skill-sources",
                              lambda job: self.check(job, skills(), again)).view()

        def set_source(p: dict) -> dict:
            ref = p.get("ref")
            if not isinstance(ref, str) or not ref.strip():
                raise ApiError("Missing or invalid 'ref'")
            if p.get("clear") is True:
                self.clear_by_hand(ref)
            else:
                source = p.get("source", "")
                if not isinstance(source, str) or len(source) > 200:
                    raise ApiError("Invalid 'source'")
                self.set_by_hand(ref, str(p.get("kind", "")), source)
            self.on_set(ref)
            return {"ok": True}

        return {"skills.check_sources": check, "skills.set_source": set_source}

    def _save(self, ref: str, found: dict, by_hand: bool) -> None:
        with self.store.transaction() as db:
            db.execute("DELETE FROM skill_sources WHERE id = ?", (ref,))
            db.execute("INSERT INTO skill_sources (id, kind, source, url, reason, by_hand, checked_at) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (ref, found["kind"], found["source"], found["url"], found["reason"], int(by_hand), now()))
