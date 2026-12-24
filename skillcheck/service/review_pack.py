"""The evidence pack: a scratch folder holding only what the reviewer of instruction files may read.

A hand review is good because it knows this machine: the hooks that really run, Claude's own notes about what went
wrong, the usage report, what is installed. Those are copied in here, and nothing else: never credentials, session
logs, settings values other than hook commands (with keys masked), or any file the owner didn't make for Claude.
What is copied from text nobody wrote for this review (notes, the usage report) has keys masked too: a key once
pasted into a note would otherwise be copied to disk and shown to Claude. The files under review are copied as they
are, because a change applied to them is written back.
The reviewer's tools can read only inside this folder."""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

from .. import hook_risks, switches
from ..mcp_risks import _KNOWN, _REFERENCE, MASK
from . import memory as mem
from .review_pieces import ReviewFile

MAX_NOTES_BYTES = 400_000       # Claude's own notes, newest first, up to this much
MAX_REPORT_CHARS = 200_000
MAX_OUTCOMES_CHARS = 50_000
_TAGS = re.compile(r"<(script|style)\b.*?</\1>|<[^>]+>", re.S | re.I)
_SAFE = re.compile(r"[^A-Za-z0-9._-]+")

DOCS_FACTS = mem.__doc__ or ""
# In prose, unlike a command line, a word after a name is usually just a word ("password manager", "token
# validation"): a value is masked only when it looks like a key. Bearer needs a digit in what follows it; a bare run
# of 32 or more letters and digits holding both is taken as a pasted key (a UUID's or a folder name's dashes break it).
_BEARER_PROSE = re.compile(r"\b((?:Bearer|Basic)\s+)(?=[A-Za-z0-9._~+/=-]*\d)([A-Za-z0-9._~+/=-]{16,})", re.I)
# Key shapes known by their start, beyond those mcp_risks knows, and webhook addresses (the address is the key).
_MORE_KNOWN = re.compile(r"\b(?:sk_(?:live|test)_\w{16,}|rk_(?:live|test)_\w{16,}|whsec_\w{16,}|hf_[A-Za-z0-9]{30,}"
                         r"|npm_[A-Za-z0-9]{30,}|glpat-[\w-]{20,}|GOCSPX-[\w-]{20,}|xapp-[\w-]{20,})"
                         r"|https?://(?:hooks\.slack\.com/services|(?:\w+\.)?discord(?:app)?\.com/api/webhooks)/\S+")
# A value given to a name ending in key (AZURE_OPENAI_KEY=..., AccountKey=... in a connection string), 16 or more
# characters, so "Esc key: pressing" stays.
_KEY_NAMED = re.compile(r"""(\b\w*key["']?\s*[:=]\s*)([^\s"'`,;)\]}]{16,})""", re.I)
_KEY_WORD_END = re.compile(r"(?:key|token|secret|password|passwd|pwd|credentials?)$", re.I)
_RANDOM = re.compile(r"(?<![\w+/-])(?=[A-Za-z0-9]*\d)(?=[A-Za-z0-9]*[A-Za-z])[A-Za-z0-9]{32,}(?![\w+/=-])")


def _named_key(m: re.Match) -> bool:
    """A value given to a key's name that is the key: the name ends in the key word (password: ..., API_KEY=...)
    or the value holds a digit or a symbol, so /tokeneconomizer:toolprune stays a command."""
    name, value = re.sub(r"[\s\"':=]", "", m.group(1)), m.group(2)
    if hook_risks._CODE.match(value) or value.isdigit() or value == MASK or _REFERENCE.match(value):
        return False
    return bool(_KEY_WORD_END.search(name) or re.search(r"[\d\W_]", value))


def masked_prose(text: str) -> str:
    """Text with every key or password spotted in it masked; a name of where a key is kept (DevSecret:HEYGEN_API_KEY,
    $TOKEN, os.environ[...]) is kept, since it says where the key lives, not what it is."""
    text = hook_risks.PEM.sub(MASK, text)
    text = _KNOWN.sub(MASK, _MORE_KNOWN.sub(MASK, text))
    text = hook_risks._QUOTED.sub(hook_risks._quoted, text)
    text = hook_risks._BARE.sub(lambda m: m.group(1) + MASK if _named_key(m) else m.group(0), text)
    text = _KEY_NAMED.sub(lambda m: m.group(0) if m.group(2) == MASK or _REFERENCE.match(m.group(2))
                          or hook_risks._CODE.match(m.group(2)) else m.group(1) + MASK, text)
    text = _BEARER_PROSE.sub(lambda m: m.group(1) + MASK, text)
    text = hook_risks._USERINFO.sub(lambda m: m.group(1) + MASK + "@", text)
    text = hook_risks._QUERY.sub(lambda m: m.group(1) + MASK, text)
    return _RANDOM.sub(MASK, text)


def _safe(name: str) -> str:
    return _SAFE.sub("_", name).strip("_") or "file"


def _write(folder: Path, rel: str, text: str) -> str:
    path = folder / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return rel


def hook_lines(settings_files: list[Path]) -> list[str]:
    """Each hook command from these settings files, its keys masked, under the moment it runs at."""
    out = []
    for file in settings_files:
        try:
            hooks = switches.read(file).get("hooks")
        except switches.SettingsError:
            continue
        if not isinstance(hooks, dict):
            continue
        for moment, groups in hooks.items():
            for group in groups if isinstance(groups, list) else []:
                matcher = group.get("matcher", "") if isinstance(group, dict) else ""
                for hook in group.get("hooks", []) if isinstance(group, dict) else []:
                    if isinstance(hook, dict) and isinstance(hook.get("command"), str):
                        out.append(f"- {file.name} · {moment}{f' ({matcher})' if matcher else ''}: "
                                   f"`{hook_risks.masked(hook['command'])}`")
    return out


def report_text(raw_html: str) -> str:
    """A usage report's words, without its markup, scripts or styles (whole: the pack cuts it after masking)."""
    text = html.unescape(_TAGS.sub(" ", raw_html))
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", text)).strip()


def _notes(rows: list[dict], first: str) -> list[tuple[str, str]]:
    """Claude's own notes (auto memory): every project's MEMORY.md and the files beside it, the reviewed project's
    first, then newest first, up to MAX_NOTES_BYTES."""
    files: list[tuple[float, bool, str, Path]] = []
    for row in rows:
        if row["kind"] != mem.AUTO:
            continue
        folder = Path(row["file"]).parent
        for f in folder.glob("*.md"):
            try:
                files.append((f.stat().st_mtime, row["project"] == first, row["project_name"] or "notes", f))
            except OSError:
                continue
    files.sort(key=lambda t: (not t[1], -t[0]))
    out, used = [], 0
    for _, _, label, f in files:
        text = mem._text(f)
        if used + len(text) > MAX_NOTES_BYTES:
            continue
        used += len(text)
        out.append((f"notes/{_safe(label)}/{_safe(f.name)}", masked_prose(text)))
    return out


def _installed(home: Path) -> str:
    claude = home / ".claude"
    parts = []
    for title, folder, pattern in (("Skills", claude / "skills", "*/SKILL.md"),
                                   ("Agents", claude / "agents", "**/*.md"),
                                   ("Commands", claude / "commands", "**/*.md")):
        names = sorted({p.parent.name if pattern.startswith("*/") else p.stem for p in folder.glob(pattern)}) \
            if folder.is_dir() else []
        parts.append(f"## {title} ({len(names)})\n" + ", ".join(names))
    return "# What is installed for Claude Code (names only)\n\n" + "\n\n".join(parts) + "\n"


def build(folder: Path, home: Path, files: list[ReviewFile], free: dict, rows: list[dict], project: str,
          report_html: str | None, outcomes: dict | None) -> list[str]:
    """Fill the pack; returns what it holds, as paths inside it."""
    held = []
    for f in files:
        held.append(_write(folder, ("files/" if f.under_review else "context/") + f.name, f.text))
    held.append(_write(folder, "free-checks.json", json.dumps(
        {k: free[k] for k in ("files", "repeats", "every_session_tokens", "every_message_tokens")}, indent=1)))
    settings = [switches.user_file(home)] + (switches.project_files(Path(project)) if project else [])
    hooks = hook_lines(settings)
    held.append(_write(folder, "hooks.md", "# Hook commands that run (keys masked)\n\n" + "\n".join(hooks) + "\n"))
    held += [_write(folder, rel, text) for rel, text in _notes(rows, project)]
    if report_html:
        held.append(_write(folder, "usage-report.md", "# Claude Code /insights usage report\n\n"
                           + masked_prose(report_text(report_html))[:MAX_REPORT_CHARS]))
    if outcomes:
        held.append(_write(folder, "usage-outcomes.json",
                           masked_prose(json.dumps(outcomes, indent=1))[:MAX_OUTCOMES_CHARS]))
    held.append(_write(folder, "installed.md", _installed(home)))
    held.append(_write(folder, "claude-code-memory-facts.md", "# How Claude Code loads these files\n\n" + DOCS_FACTS))
    return held
