"""Resolve what the user pointed at into a list of Skill objects.

Accepted targets:
  * a local skill folder (contains SKILL.md)
  * a local folder of skills (e.g. ~/.claude/skills, a cloned repo)
  * a GitHub repo: https://github.com/owner/repo[/tree/<ref>/<path>], owner/repo, owner/repo/sub/path
  * the word "library" (shorthand for ~/.claude/skills)

Remote repos are fetched into a cache and are only ever *read* - nothing in
them is executed by skillcheck itself.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from .models import Skill
from .runner import remove_tree, run

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".tox"}
CACHE_DIR = Path(os.environ.get("SKILLCHECK_CACHE", Path.home() / ".skillcheck" / "cache"))
GITHUB_RE = re.compile(
    r"^(?:https?://github\.com/|gh:|github:)?(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+?)(?:\.git)?"
    r"(?:/tree/(?P<ref>[^/]+))?(?:/(?P<sub>.*?))?/?$"
)


class TargetError(Exception):
    pass


# ---------------------------------------------------------------- frontmatter
def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Small YAML-frontmatter reader (stdlib only). Handles scalars, quoted
    strings, folded/literal blocks and simple lists - enough for SKILL.md."""
    if not text.startswith("---"):
        return {}, text
    m = re.match(r"^---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|$)", text, re.S)
    if not m:
        return {}, text
    raw, body = m.group(1), text[m.end():]
    try:  # use PyYAML when it happens to be installed
        import yaml  # type: ignore

        data = yaml.safe_load(raw) or {}
        if isinstance(data, dict):
            return data, body
    except Exception:
        pass
    data: dict = {}
    lines = raw.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        km = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if not km:
            i += 1
            continue
        key, val = km.group(1), km.group(2).strip()
        if val in (">", ">-", "|", "|-", ">+", "|+"):
            block = []
            i += 1
            while i < len(lines) and (lines[i].startswith((" ", "\t")) or not lines[i].strip()):
                block.append(lines[i].strip())
                i += 1
            data[key] = (" " if val.startswith(">") else "\n").join(b for b in block).strip()
            continue
        if val == "":
            items, j = [], i + 1
            while j < len(lines) and re.match(r"^\s+-\s+", lines[j]):
                items.append(re.sub(r"^\s+-\s+", "", lines[j]).strip().strip("'\""))
                j += 1
            if items:
                data[key] = items
                i = j
                continue
            nested, j = {}, i + 1
            while j < len(lines) and lines[j].startswith((" ", "\t")):
                nm = re.match(r"^\s+([A-Za-z0-9_-]+):\s*(.*)$", lines[j])
                if nm:
                    nested[nm.group(1)] = nm.group(2).strip().strip("'\"")
                j += 1
            data[key] = nested if nested else ""
            i = j
            continue
        if val.startswith("[") and val.endswith("]"):
            data[key] = [v.strip().strip("'\"") for v in val[1:-1].split(",") if v.strip()]
        else:
            data[key] = val.strip("'\"") if (val[:1] in "'\"" and val[-1:] == val[:1]) else val
        i += 1
    return data, body


def load_skill(skill_dir: Path, root: Path, source: dict | None = None) -> Skill:
    skill_md = skill_dir / "SKILL.md"
    text = skill_md.read_text(encoding="utf-8", errors="replace")
    fm, body = parse_frontmatter(text)
    files = []
    # Skipped folders are never entered (a node_modules can be large or unreadable), and an unreadable folder
    # elsewhere is left out rather than failing the whole listing.
    for dirpath, dirnames, filenames in os.walk(skill_dir, onerror=lambda _e: None):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        base = Path(dirpath).relative_to(skill_dir)
        files += [(base / f).as_posix() for f in filenames]
    files.sort()
    name = str(fm.get("name") or skill_dir.name)
    try:
        rel = skill_dir.relative_to(root).as_posix()
    except ValueError:
        rel = skill_dir.name
    return Skill(name=name, path=str(skill_dir), rel=rel if rel != "." else skill_dir.name,
                 frontmatter=fm, body=body, files=files, source=dict(source or {}))


def discover(root: Path, max_depth: int = 6) -> list[Path]:
    found: list[Path] = []
    root = root.resolve()

    def walk(d: Path, depth: int) -> None:
        if depth > max_depth:
            return
        if (d / "SKILL.md").is_file():
            found.append(d)
            return  # a skill's own sub-folders are part of the skill
        try:
            children = sorted(c for c in d.iterdir() if c.is_dir() and not c.is_symlink())
        except OSError:
            return
        for c in children:
            if c.name not in SKIP_DIRS and not c.name.startswith("."):
                walk(c, depth + 1)
            elif c.name in (".claude", ".agents", ".github"):  # common skill homes inside repos
                walk(c, depth + 1)

    walk(root, 0)
    return found


# ---------------------------------------------------------------- github
def _gh_api(path: str) -> dict | list | None:
    req = urllib.request.Request(f"https://api.github.com{path}", headers={"Accept": "application/vnd.github+json",
                                                                         "User-Agent": "skillcheck"})
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if tok:
        req.add_header("Authorization", f"Bearer {tok}")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except Exception:
        return None


def parse_github(target: str) -> dict | None:
    if os.path.exists(os.path.expanduser(target)):
        return None
    t = target.strip()
    if not (t.startswith(("http://github.com", "https://github.com", "gh:", "github:")) or
            re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(/.*)?$", t)):
        return None
    m = GITHUB_RE.match(t)
    if not m:
        return None
    return {"owner": m.group("owner"), "repo": m.group("repo"), "ref": m.group("ref") or "",
            "sub": (m.group("sub") or "").strip("/")}


def fetch_github(info: dict, refresh: bool = False) -> tuple[Path, dict]:
    owner, repo, ref = info["owner"], info["repo"], info["ref"]
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    dest = CACHE_DIR / f"{owner}__{repo}__{ref or 'HEAD'}".replace("/", "_")
    url = f"https://github.com/{owner}/{repo}"
    meta = {"type": "github", "owner": owner, "repo": repo, "ref": ref, "url": url, "sha": ""}
    if dest.exists() and refresh and not remove_tree(dest):
        raise TargetError(f"Could not clear the earlier download at {dest}")
    if not dest.exists():
        git = shutil.which("git")
        ok = False
        if git:
            cmd = [git, "clone", "--depth", "1", "--quiet"]
            if ref:
                cmd += ["--branch", ref]
            cmd += [url + ".git", str(dest)]
            ok = run(cmd, timeout=300, env={"GIT_TERMINAL_PROMPT": "0"}, shims=False).rc == 0
        if not ok:  # fall back to a zip download (no git needed)
            if not remove_tree(dest):                    # what a stopped clone left behind
                raise TargetError(f"Could not clear a stopped download at {dest}")
            zurl = f"https://codeload.github.com/{owner}/{repo}/zip/{'refs/heads/' + ref if ref else 'HEAD'}"
            try:
                with urllib.request.urlopen(urllib.request.Request(zurl, headers={"User-Agent": "skillcheck"}),
                                            timeout=120) as r:
                    data = r.read()
            except Exception as e:  # noqa: BLE001
                raise TargetError(f"Could not download {url}: {e}") from e
            tmp = Path(tempfile.mkdtemp(prefix="skillcheck-"))
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                z.extractall(tmp)
            inner = next(tmp.iterdir())
            shutil.move(str(inner), dest)
            remove_tree(tmp)
    if (dest / ".git").exists() and shutil.which("git"):
        meta["sha"] = run(["git", "-C", str(dest), "rev-parse", "HEAD"], timeout=30, shims=False).stdout.strip()
    if not meta["sha"]:
        c = _gh_api(f"/repos/{owner}/{repo}/commits/{ref or 'HEAD'}")
        if isinstance(c, dict):
            meta["sha"] = c.get("sha", "")
    return dest, meta


# ---------------------------------------------------------------- resolve
def resolve(target: str, refresh: bool = False) -> tuple[Path, list[Skill], dict]:
    """Returns (root, skills, source_meta)."""
    if target.strip().lower() in ("library", "~/.claude/skills"):
        target = str(Path.home() / ".claude" / "skills")
    source: dict = {"type": "local", "input": target}
    gh = parse_github(target)
    if gh:
        repo_dir, meta = fetch_github(gh, refresh=refresh)
        source = {**meta, "input": target}
        root = repo_dir / gh["sub"] if gh["sub"] else repo_dir
        if not root.exists():
            raise TargetError(f"Path '{gh['sub']}' not found in {meta['url']}")
    else:
        root = Path(os.path.expanduser(target)).resolve()
        if not root.exists():
            raise TargetError(f"Not found: {target}")
        if root.is_file() and root.name.upper() == "SKILL.MD":
            root = root.parent
    dirs = discover(root)
    if not dirs:
        raise TargetError(f"No SKILL.md found under {root}")
    skills = []
    for d in dirs:
        s_src = dict(source)
        if source.get("type") == "github":
            s_src["path"] = d.relative_to(repo_dir).as_posix() if d != repo_dir else ""
        skills.append(load_skill(d, root, s_src))
    return root, skills, source
