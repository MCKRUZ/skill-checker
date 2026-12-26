"""Reading the sealed box's JSON files. They are untrusted, and JSON can carry half of a two-part character ("\\ud800").
Python keeps it, then fails when the text is written out as UTF-8: that lost a paid run's result, or silently dropped
every later reply about the skill. Every engine reader of a box file goes through json_text (tests/test_box_text.py)."""
from __future__ import annotations

import json
from typing import Any


def clean(text: str) -> str:
    """`text` as valid UTF-8: half a character becomes "?"."""
    return text.encode("utf-8", "replace").decode("utf-8")


def json_text(data: bytes) -> Any:
    """The parsed file with every string and key made valid. Walked without recursion, so nesting the parser took
    cannot make this fail."""
    value = json.loads(data)
    if isinstance(value, str):
        return clean(value)
    stack: list[Any] = [value]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            pairs = list(node.items())
            node.clear()
            for key, item in pairs:
                node[clean(key)] = _visit(item, stack)
        elif isinstance(node, list):
            node[:] = [_visit(item, stack) for item in node]
    return value


def _visit(item: Any, stack: list[Any]) -> Any:
    if isinstance(item, str):
        return clean(item)
    if isinstance(item, (dict, list)):
        stack.append(item)
    return item
