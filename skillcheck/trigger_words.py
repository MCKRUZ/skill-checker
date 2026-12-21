"""The words in a skill's description that people use to ask for it.

Claude picks a skill by matching a request against its listed description. When Improve shortens that description,
it must not drop these words, or Claude stops picking the skill for the requests they named. The kinds of words follow
skill-compact's trigger-word guard (MIT): quoted phrases, /commands, kebab-case and CamelCase names, and acronyms."""
from __future__ import annotations

import re

from .skill_listing import LISTING_LIMIT, listed_text

WORD_RE = re.compile(
    r"[\"“”`]([^\"“”`\n]{2,60})[\"“”`]"            # a quoted phrase
    r"|(?<![\w/])(/[a-z][\w:-]{1,40})"              # a /command
    r"|\b([a-z0-9]+(?:-[a-z0-9]+)+)\b"              # a kebab-case name
    r"|\b([A-Za-z0-9]*[a-z][A-Z][A-Za-z0-9]*)\b"    # a CamelCase name: a capital inside the word
    r"|\b([A-Z][A-Z0-9]*[A-Z][A-Z0-9]*)(?=s?\b)")   # an acronym: two or more capitals

# Everyday English, not names: dropping "self-contained" or a shouted "NOT" mustn't throw away an Improve run.
PLAIN_PREFIXES = {"all", "anti", "auto", "built", "check", "co", "cross", "end", "first", "full", "hand", "high",
                  "long", "low", "multi", "non", "off", "on", "one", "open", "out", "pre", "re", "real", "self",
                  "semi", "short", "single", "step", "sub", "third", "two", "up", "well", "work", "write"}
EMPHASIS = {"ALWAYS", "AND", "DO", "DON", "IMPORTANT", "MUST", "NEVER", "NO", "NOT", "ONLY", "OR", "THE"}


def _plain(word: str) -> bool:
    return word in EMPHASIS or ("-" in word and word.split("-")[0].lower() in PLAIN_PREFIXES)


def words(text: str) -> list[str]:
    """The trigger words in the text, in the order they appear, each once."""
    found: dict[str, str] = {}
    for m in WORD_RE.finditer(text):
        word = next(g for g in m.groups() if g).strip()
        if not (m[1] is None and _plain(word)):          # a quoted phrase is always kept
            found.setdefault(word.lower(), word)
    return list(found.values())


def lost(old: dict, new: dict) -> list[str]:
    """Trigger words Claude saw in the old frontmatter that a shorter new one no longer has anywhere it is listed."""
    before, after = listed_text(old), listed_text(new)
    if len(after) >= len(before):
        return []
    kept = after.lower()
    return [w for w in words(before[:LISTING_LIMIT]) if w.lower() not in kept]
