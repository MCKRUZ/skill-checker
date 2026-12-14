"""What changed between two folders (two versions of a skill): which files were added, removed or changed, and a
unified diff of each changed text file."""
from __future__ import annotations

import difflib
from pathlib import Path

MAX_DIFF_BYTES = 512_000  # files larger than this are listed as changed without their lines
MAX_DIFF_LINES = 4_000


def _files(root: Path) -> dict[str, Path]:
    return {f.relative_to(root).as_posix(): f for f in sorted(root.rglob("*")) if f.is_file()}


def _text(data: bytes) -> list[str] | None:
    """The file's lines without their line endings, or None for binary or oversized files."""
    if len(data) > MAX_DIFF_BYTES or b"\0" in data[:8192]:
        return None
    return data.decode("utf-8", errors="replace").splitlines()


def _endings(data: bytes) -> tuple[bool, bool]:
    return b"\r\n" in data, b"\n" in data.replace(b"\r\n", b"")


def _entry(path: str, status: str, old: bytes, new: bytes) -> dict:
    a, b = _text(old), _text(new)
    if a is None or b is None:
        return {"path": path, "status": status, "binary": True, "added": 0, "removed": 0, "diff": ""}
    # Lines are compared without their endings, so a file saved with other line endings doesn't show as
    # entirely rewritten; the change of endings is reported on its own.
    endings_changed = status == "changed" and _endings(old) != _endings(new)
    lines = list(difflib.unified_diff(a, b, f"a/{path}", f"b/{path}", n=3, lineterm=""))
    added = sum(1 for ln in lines if ln.startswith("+") and not ln.startswith("+++"))
    removed = sum(1 for ln in lines if ln.startswith("-") and not ln.startswith("---"))
    truncated = len(lines) > MAX_DIFF_LINES
    text = "".join(ln + "\n" for ln in lines[:MAX_DIFF_LINES])
    return {"path": path, "status": status, "binary": False, "added": added, "removed": removed,
            "diff": text, "truncated": truncated, "line_endings_changed": endings_changed}


def diff_folders(old: Path, new: Path) -> dict:
    """Every file that differs between the two folders, sorted by path, with counts per status."""
    a, b = _files(old), _files(new)
    files: list[dict] = []
    for path in sorted(a.keys() | b.keys()):
        if path not in b:
            files.append(_entry(path, "removed", a[path].read_bytes(), b""))
        elif path not in a:
            files.append(_entry(path, "added", b"", b[path].read_bytes()))
        else:
            old_bytes, new_bytes = a[path].read_bytes(), b[path].read_bytes()
            if old_bytes != new_bytes:
                files.append(_entry(path, "changed", old_bytes, new_bytes))
    summary = {s: sum(1 for f in files if f["status"] == s) for s in ("added", "removed", "changed")}
    return {"files": files, "summary": summary}
