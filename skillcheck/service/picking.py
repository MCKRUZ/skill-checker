"""Whether a rewritten description still gets the skill picked for the requests the old one was picked for.

Claude's answer to one request varies from try to try, so one try each can miss a lost request or invent one, and each
is asked TRIES times. A request counts as lost only if the old description handled it nearly every time and the new
one doesn't."""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from ..adapters.live import LLM, catalog_of, pick
from ..models import Skill

Requests = list[tuple[str, bool]]       # a request, and whether the skill should be picked for it
TRIES = 5
HANDLED = 4                             # right this often or more: the description handles the request
FAILED = 2                              # right this often or less: it doesn't
AT_ONCE = 4                             # claude programs running side by side
_LISTED_KEYS = ("description", "when_to_use")


def lost_requests(old: Skill, new: Skill, requests: Requests, model: str,
                  cancelled: Callable[[], bool] = lambda: False) -> list[str]:
    """The requests the old description handled and the new one fails. The old one is asked only about requests the
    new one fails, so a good rewrite costs half as much to test."""
    failed = [r for r, right in _right(new, requests, model, cancelled) if right <= FAILED]
    return [r[0] for r, right in _right(old, failed, model, cancelled) if right >= HANDLED]


def _right(skill: Skill, requests: Requests, model: str, cancelled: Callable[[], bool]) -> list[tuple]:
    """Each request with how many of its tries Claude got right: picked the skill, or left it alone."""
    catalog = catalog_of([skill])

    def ask(request: tuple[str, bool]) -> bool:
        if cancelled():
            return False
        return (pick(LLM(model), catalog, request[0]) == skill.name) == request[1]

    with ThreadPoolExecutor(AT_ONCE) as pool:
        answers = list(pool.map(ask, [r for r in requests for _ in range(TRIES)]))
    return [(r, sum(answers[i * TRIES:(i + 1) * TRIES])) for i, r in enumerate(requests)]


def with_description_of(old: str, new: str) -> str:
    """The SKILL.md text `new` with the description and when_to_use of `old`, and nothing else changed."""
    head, body = _split(new)
    blocks = _blocks(head)
    at = next((i for i, (key, _) in enumerate(blocks) if key in _LISTED_KEYS), len(blocks))
    listed = [_valid(key, text) for key, text in _blocks(_split(old)[0]) if key in _LISTED_KEYS]
    kept = [[text for key, text in part if key not in _LISTED_KEYS] for part in (blocks[:at], blocks[at:])]
    return "".join(kept[0] + listed + kept[1]) + body


def _split(text: str) -> tuple[str, str]:
    """The opening line and frontmatter of a SKILL.md, and everything from its closing line on."""
    m = re.match(r"---[ \t]*\n.*?\n(?=---[ \t]*(?:\n|\Z))", text, re.S)
    if not m:
        raise ValueError("SKILL.md has no frontmatter")
    return m[0], text[m.end():]


def _blocks(head: str) -> list[tuple[str, str]]:
    """The frontmatter cut into its top-level fields, each (name, its lines); the opening line has no name."""
    blocks: list[tuple[str, str]] = []
    for line in head.splitlines(keepends=True):
        key = re.match(r"([A-Za-z0-9_-]+):", line)
        if key or not blocks:
            blocks.append((key[1] if key else "", line))
        else:
            blocks[-1] = (blocks[-1][0], blocks[-1][1] + line)
    return blocks


def _valid(key: str, text: str) -> str:
    """A field as it was, or quoted if it is one plain line holding ": " or " #", which YAML doesn't allow."""
    value = text.partition(":")[2].strip()
    if "\n" in value or value[:1] in "\"'|>" or not re.search(r":\s| #", value):
        return text
    return f"{key}: {json.dumps(value, ensure_ascii=False)}\n"
