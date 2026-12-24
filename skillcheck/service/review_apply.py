"""Turning the owner's decisions on a review into new file texts.

Only decided pieces change: "proposal" takes the review's recommendation (change: the new text; remove: gone; move:
gone here and added to its target file; new: added after the piece it names, or at the end of its file), "remove"
takes the piece out, and "keep", "discuss" or no decision leave it exactly as it is. A piece keeps its own trailing
blank lines, so spacing between pieces stays as it was."""
from __future__ import annotations

PROPOSAL, KEEP, REMOVE, DISCUSS = CHOICES = ("proposal", "keep", "remove", "discuss")


def _fit(proposed: str, original: str) -> str:
    """The proposed text with the original piece's trailing blank lines."""
    tail = original[len(original.rstrip("\n")):] or "\n"
    return proposed.rstrip("\n") + tail


def _joined(base: str, extra: str) -> str:
    if not base:
        return extra.rstrip("\n") + "\n"
    return base.rstrip("\n") + "\n\n" + extra.rstrip("\n") + "\n"


def new_texts(pieces: list[dict], items: list[dict], choices: dict[str, str]) -> dict[str, str]:
    """Each file's text after the decisions, for every file under review (unchanged ones included)."""
    by_piece = {i["piece"]: i for i in items if i.get("piece")}
    files: dict[str, list[str]] = {}
    added: dict[str, list[str]] = {}          # target file -> texts added at its end
    for p in pieces:
        item = by_piece.get(p["id"])
        choice = choices.get(item["id"], "") if item else ""
        out = p["text"]
        if item and choice == REMOVE:
            out = ""
        elif item and choice == PROPOSAL:
            if item["rec"] == "change":
                out = _fit(item["proposed"], p["text"])
            elif item["rec"] == "remove":
                out = ""
            elif item["rec"] == "move":
                out = ""
                added.setdefault(item["target"], []).append(item["proposed"])
        files.setdefault(p["file"], []).append(out)
        for new in (i for i in items if i["rec"] == "new" and i.get("after") == p["id"]
                    and choices.get(i["id"]) == PROPOSAL and i["target"] == p["file"]):
            prev = files[p["file"]][-1]
            gap = "" if not prev or prev.endswith("\n\n") else "\n" if prev.endswith("\n") else "\n\n"
            files[p["file"]].append(gap + _fit(new["proposed"], "\n\n"))
    placed = {i["id"] for i in items if i["rec"] == "new" and any(i.get("after") == p["id"] and i["target"] == p["file"]
                                                                   for p in pieces)}
    for i in items:
        if i["rec"] == "new" and choices.get(i["id"]) == PROPOSAL and i["id"] not in placed:
            added.setdefault(i["target"], []).append(i["proposed"])
    texts = {name: "".join(parts) for name, parts in files.items()}
    for target, extras in added.items():
        if target in texts:
            for extra in extras:
                texts[target] = _joined(texts[target], extra)
    return texts
