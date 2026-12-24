"""Running Claude for a review of instruction files, and checking what comes back before anyone sees it.

Each run is the claude program with no settings, hooks, plugins or MCP servers of the owner's, in the evidence pack
folder, with only the tools its step needs: reading inside the pack (Read, Grep, Glob) or the web (WebSearch,
WebFetch). Nothing it says is trusted as is: every piece it names must exist, every recommendation must come from
the fixed list, and evidence counts only when its quote is really in the pack file it names."""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

from ..claude_cli import locked_args
from ..runner import ProcResult, short_err, stream, which
from .review_briefs import CONFIDENCE, RECS

READ_TOOLS = ("Read", "Grep", "Glob")
WEB_TOOLS = ("WebSearch", "WebFetch")
TIMEOUT_S = 1800
MAX_TEXT = 4000
MAX_PROPOSED = 20_000
VERDICTS = ("agree", "corrected", "disagree")


class RunError(Exception):
    """A run that gave nothing usable; the message says why in plain words. `cost_usd` is what it spent."""

    def __init__(self, message: str, cost_usd: float = 0.0) -> None:
        super().__init__(message)
        self.cost_usd = cost_usd


@dataclass(frozen=True)
class Run:
    text: str
    cost_usd: float
    cut_off: bool                 # stopped before it finished: its spending cap, its turns, a safety filter
    why: str = "it reached its spending cap"


def run_claude(prompt: str, folder: Path, tools: tuple[str, ...], model: str, budget_usd: float,
               cancel: threading.Event | None = None) -> Run:
    exe = which("claude")
    if not exe:
        raise RunError("It needs the claude program, which isn't installed")
    env = {k: None for k in os.environ if k == "CLAUDECODE" or k.startswith("CLAUDE_CODE_")}
    allowed = ["Read(./**)"] if "Read" in tools else []
    allowed += [t for t in tools if t in WEB_TOOLS]
    with tempfile.TemporaryDirectory(prefix="skillcheck-review-", ignore_cleanup_errors=True) as config:
        cmd = [exe, "-p", "--output-format", "json", "--model", model, *locked_args(Path(config)),
               "--tools", ",".join(tools), "--permission-mode", "dontAsk", "--no-session-persistence",
               "--max-budget-usd", f"{int(budget_usd * 100) / 100:.2f}", "--allowedTools", *allowed]
        res = stream(cmd, input_text=prompt, timeout=TIMEOUT_S, env=env, cwd=str(folder), cancel=cancel)
    return read_result(res)


def read_result(res: ProcResult) -> Run:
    """What one `claude -p --output-format json` run gave. A run that did not end in plain success (its spending
    cap, its turn limit, a safety filter) is returned cut off, with what it spent, even when it wrote no result."""
    data = _json(res.stdout)
    cost = data.get("total_cost_usd") if isinstance(data, dict) else None
    spent = float(cost) if isinstance(cost, (int, float)) else 0.0
    if res.cancelled:
        raise RunError("Cancelled", spent)
    if not isinstance(data, dict):
        raise RunError(f"Claude didn't answer: {short_err(res)}" if res.rc != 0 else "Claude's reply couldn't be read",
                       spent)
    subtype = str(data.get("subtype", ""))
    raw = data.get("result")
    result = raw if isinstance(raw, str) else ""
    if subtype == "success" and not data.get("is_error") and not data.get("safety_stops"):
        if not result:
            raise RunError("Claude's reply was empty", spent)
        return Run(result, spent, False)
    why = ("it reached its spending cap" if "budget" in subtype else
           "a safety filter stopped it" if data.get("safety_stops") else
           "it ran out of turns" if "turns" in subtype else f"Claude stopped ({subtype or 'error'})")
    return Run(result, spent, True, why)


def _json(text: str) -> object:
    start, end = text.find("{"), text.rfind("}")
    try:
        return json.loads(text[start:end + 1]) if 0 <= start < end else None
    except ValueError:
        return None


def _text(value: object, limit: int = MAX_TEXT) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def _squash(text: str) -> str:
    return " ".join(text.split()).casefold()


def evidence(raw: object, pack: Path, held: set[str]) -> list[dict]:
    """The evidence entries whose source is in the pack and whose quote is really in it, each marked found or not."""
    out = []
    for e in raw if isinstance(raw, list) else []:
        if not isinstance(e, dict):
            continue
        source, quote = _text(e.get("source"), 300).replace("\\", "/"), _text(e.get("quote"), 600)
        if source not in held or not quote:
            continue
        try:
            found = _squash(quote) in _squash((pack / source).read_text(encoding="utf-8"))
        except OSError:
            found = False
        out.append({"source": source, "quote": quote, "found": found})
    return out


def _item(raw: dict, item_id: str, pack: Path, held: set[str]) -> dict:
    rec = raw.get("rec") if raw.get("rec") in RECS else "keep"
    proposed = _text(raw.get("proposed"), MAX_PROPOSED) if rec in ("change", "move", "new") else ""
    return {"id": item_id, "piece": raw.get("piece", ""), "rec": rec, "title": _text(raw.get("title"), 200),
            "purpose": _text(raw.get("purpose")), "why": _text(raw.get("why")), "advice": _text(raw.get("advice")),
            "confidence": raw.get("confidence") if raw.get("confidence") in CONFIDENCE else "Low",
            "evidence": evidence(raw.get("evidence"), pack, held), "proposed": proposed,
            "target": _text(raw.get("target"), 300), "after": _text(raw.get("after"), 40)}


def read_review(text: str, pieces: list[dict], reviewed: set[str], pack: Path, held: set[str]) -> dict:
    """The review's items: one per piece under review, in file order, then the new pieces it proposes. A piece it
    said nothing usable about is marked so, never silently kept."""
    data = _json(text)
    rows = data.get("pieces") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise RunError("Claude's review couldn't be read")
    ids = [p["id"] for p in pieces if p["file"] in reviewed]
    given: dict[str, dict] = {}
    new: list[dict] = []
    for row in (r for r in rows if isinstance(r, dict)):
        piece = row.get("piece")
        if row.get("rec") == "new":
            if row.get("target") in reviewed and _text(row.get("proposed")):
                new.append(_item(row, f"n{len(new) + 1}", pack, held))
        elif isinstance(piece, str) and piece in ids and piece not in given:
            item = _item(row, piece, pack, held)
            if item["rec"] == "move" and (item["target"] not in reviewed or not item["proposed"]):
                item = {**item, "rec": "change" if item["proposed"] else "keep"}
            if item["rec"] == "change" and not item["proposed"]:
                item = {**item, "rec": "keep", "advice": item["advice"] + " (It proposed no new text.)"}
            given[piece] = item
    missing = {"rec": "review", "advice": "Claude said nothing usable about this piece.", "confidence": "Low"}
    items = [given.get(i) or {**_item({}, i, pack, held), **missing, "piece": i} for i in ids]
    return {"summary": _text(data.get("summary"), 3000) if isinstance(data, dict) else "", "items": items + new}


def read_check(text: str, items: list[dict]) -> dict[str, dict]:
    """The checker's verdict per item id; a fix only of the fields it may change."""
    data = _json(text)
    rows = data.get("checks") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise RunError("The check couldn't be read")
    known = {i["id"] for i in items}
    out: dict[str, dict] = {}
    for row in (r for r in rows if isinstance(r, dict)):
        item, verdict = row.get("item"), row.get("verdict")
        if not isinstance(item, str) or item not in known or item in out or verdict not in VERDICTS:
            continue
        fix_given = row.get("fix")
        raw_fix: dict = fix_given if isinstance(fix_given, dict) else {}
        fix = {k: _text(v, MAX_PROPOSED if k == "proposed" else MAX_TEXT) for k, v in raw_fix.items()
               if k in ("advice", "proposed") and _text(v)}
        if raw_fix.get("rec") in RECS:
            fix["rec"] = raw_fix["rec"]
        if raw_fix.get("confidence") in CONFIDENCE:
            fix["confidence"] = raw_fix["confidence"]
        out[item] = {"verdict": verdict, "note": _text(row.get("note")), "fix": fix}
    return out


def read_talk(text: str) -> dict:
    data = _json(text)
    if not isinstance(data, dict) or not _text(data.get("advice")):
        raise RunError("Claude's answer couldn't be read")
    return {"rec": data["rec"] if data.get("rec") in RECS else "keep", "advice": _text(data.get("advice")),
            "proposed": _text(data.get("proposed"), MAX_PROPOSED),
            "confidence": data["confidence"] if data.get("confidence") in CONFIDENCE else "Low",
            "reply": _text(data.get("reply"), 1000)}


def has_sources(text: str) -> bool:
    return bool(re.search(r"https?://\S+", text))
