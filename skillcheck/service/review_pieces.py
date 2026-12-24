"""A review's free part: instruction files cut into pieces at their headings, and what can be found without asking
Claude: what each piece costs every time it loads, when each file loads, and passages repeated across files.

A piece runs from one heading (#, ## or ###, outside fenced code) to the next; whatever comes before the first
heading, frontmatter included, is the file's top piece. A piece's hash is taken of its text, so a decision made on
it holds only while that text is unchanged."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

HEADING = re.compile(r"^#{1,3}\s+\S")
FENCE = re.compile(r"^\s*(```|~~~)")
MIN_REPEAT_CHARS = 40          # a shorter line ("## Testing", "- Keep it short") repeats by chance
_MARKUP = re.compile(r"^[\s>*\-+\d.)#]+|[*_`]+")


@dataclass(frozen=True)
class ReviewFile:
    name: str                  # as the review shows it: CLAUDE.md, rules/testing.md
    path: str                  # absolute
    text: str
    loads: str                 # "every session", "with matching files", "auto memory index"
    under_review: bool         # False: given to the reviewer as context only
    kind: str = ""             # memory or rule (the Memory & rules page's), hooked or agent (review_files)


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def tokens(text: str) -> int:
    return round(len(text) / 4)


def cut(file: ReviewFile, index: int) -> list[dict]:
    """The file's pieces, in order; their texts joined give the file back exactly."""
    lines = file.text.split("\n")
    starts, fenced = [0], False
    for i, line in enumerate(lines):
        if FENCE.match(line):
            fenced = not fenced
        elif not fenced and i > 0 and HEADING.match(line):
            starts.append(i)
    if len(starts) > 1 and not "\n".join(lines[:starts[1]]).strip():
        starts = [0] + starts[2:]              # blank lines before the first heading belong to it
    pieces = []
    for n, start in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(lines)
        text = "\n".join(lines[start:end]) + ("\n" if end < len(lines) else "")
        first = next((line.strip() for line in lines[start:end] if line.strip()), "")
        heading = first if HEADING.match(first) else ""
        pieces.append({"id": f"{index}.{n}", "file": file.name, "heading": heading, "start": start + 1,
                       "end": end, "text": text, "tokens": tokens(text), "hash": _hash(text)})
    return pieces


def _norm(line: str) -> str:
    return " ".join(_MARKUP.sub("", line).lower().split())


def repeats(pieces: list[dict]) -> list[dict]:
    """Lines that say the same thing, word for word once markup is set aside, in more than one file."""
    where: dict[str, list[tuple[str, str]]] = {}
    for p in pieces:
        for line in p["text"].split("\n"):
            key = _norm(line)
            if len(key) >= MIN_REPEAT_CHARS:
                where.setdefault(key, []).append((p["file"], p["id"]))
    out = []
    for key, places in where.items():
        files = {f for f, _ in places}
        if len(files) > 1:
            out.append({"text": key, "files": sorted(files), "pieces": sorted({pid for _, pid in places})})
    return sorted(out, key=lambda r: (-len(r["files"]), r["text"]))


def free_checks(files: list[ReviewFile]) -> dict:
    """Pieces of every file, what each file costs per load, and repeats across files."""
    pieces = [p for i, f in enumerate(files) for p in cut(f, i)]
    every = [f for f in files if f.loads == "every session"]
    return {
        "files": [{"name": f.name, "path": f.path, "loads": f.loads, "under_review": f.under_review,
                   "tokens": tokens(f.text), "lines": f.text.count("\n") + 1} for f in files],
        "pieces": pieces,
        "repeats": repeats(pieces),
        "every_session_tokens": sum(tokens(f.text) for f in every),
        "every_message_tokens": sum(tokens(f.text) for f in files if f.loads.startswith("every message")),
    }
