"""The file steps that retire a skill or move it into a project. Every step can be undone and none deletes what a
person made: a folder taken out of Claude Code's way is moved (to the archive or the skill library), a copy that is
undone goes to the archive, and removing a link never touches the folder it points at.

A step is a plain dict, so a change can be stored and undone later:
    {"op": "move",   "src": ..., "dst": ...}                       rename a folder
    {"op": "copy",   "src": ..., "dst": ..., "archive": ...}       copy a folder; undo moves the copy to `archive`
    {"op": "link",   "dst": ..., "target": ..., "kind": ...}       make a folder link
    {"op": "unlink", "src": ..., "target": ..., "kind": ...}       remove a folder link
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from .runner import is_link


class StepError(Exception):
    """A step could not be done or undone; the message says why in plain words."""


def link_kind(p: Path) -> str:
    return "junction" if os.path.isjunction(p) else "symlink"


def new_link_kind() -> str:
    """Junctions need no special rights on Windows; elsewhere a symlink is the only kind."""
    return "junction" if sys.platform == "win32" else "symlink"


def same_place(a: str | Path, b: str | Path) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def make_link(at: Path, target: Path, kind: str) -> None:
    at.parent.mkdir(parents=True, exist_ok=True)
    if kind == "junction" and sys.platform == "win32":
        import _winapi
        _winapi.CreateJunction(str(target), str(at))
    else:
        os.symlink(target, at, target_is_directory=True)


def drop_link(p: Path) -> None:
    """Remove a folder link; the folder it points at is left exactly as it is."""
    if not is_link(p):
        raise StepError(f"{p} is not a link, so it was left alone")
    if sys.platform == "win32":
        os.rmdir(p)
    else:
        os.unlink(p)


def _free(p: Path) -> None:
    if os.path.lexists(p):
        raise StepError(f"{p} already exists, and skillcheck never overwrites")


def _there(p: Path, what: str) -> None:
    if not os.path.lexists(p):
        raise StepError(f"{what} {p} is gone")


def _points_at(link: Path, target: str) -> None:
    if not is_link(link) or not same_place(link, target):
        raise StepError(f"{link} is no longer a link to {target}")


def do(step: dict) -> None:
    op = step["op"]
    if op == "move":
        src, dst = Path(step["src"]), Path(step["dst"])
        _there(src, "The folder")
        _free(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.rename(src, dst)
    elif op == "copy":
        src, dst = Path(step["src"]), Path(step["dst"])
        _there(src, "The folder")
        _free(dst)
        shutil.copytree(src, dst, symlinks=True)
    elif op == "link":
        dst, target = Path(step["dst"]), Path(step["target"])
        _there(target, "The folder")
        _free(dst)
        make_link(dst, target, step["kind"])
    elif op == "unlink":
        _points_at(Path(step["src"]), step["target"])
        drop_link(Path(step["src"]))
    else:
        raise StepError(f"Unknown step {op}")


def undo(step: dict) -> bool:
    """Reverse one step. False when its result is already in place (an installer put the same link back), so
    there is nothing to do, and nothing to reverse if a later step fails."""
    op = step["op"]
    if op == "unlink" and is_link(Path(step["src"])) and same_place(step["src"], step["target"]):
        return False
    if op == "move":
        do({"op": "move", "src": step["dst"], "dst": step["src"]})
    elif op == "copy":
        do({"op": "move", "src": step["dst"], "dst": step["archive"]})
    elif op == "link":
        _points_at(Path(step["dst"]), step["target"])
        drop_link(Path(step["dst"]))
    elif op == "unlink":
        do({"op": "link", "dst": step["src"], "target": step["target"], "kind": step["kind"]})
    else:
        raise StepError(f"Unknown step {op}")
    return True


def _run(steps: list[dict], forward, backward) -> None:
    """Do every step, or none: when one fails, the steps already done are reversed."""
    done: list[dict] = []
    try:
        for step in steps:
            if forward(step) is not False:
                done.append(step)
    except (OSError, StepError) as e:
        stuck = []
        for step in reversed(done):
            try:
                backward(step)
            except (OSError, StepError) as again:
                stuck.append(str(again))
        if stuck:
            raise StepError(f"{e}. Putting things back also failed: {'; '.join(stuck)}") from e
        raise StepError(f"{e}. Nothing was changed.") from e


def apply_all(steps: list[dict]) -> None:
    _run(steps, do, undo)


def undo_all(steps: list[dict]) -> None:
    _run(list(reversed(steps)), undo, do)
