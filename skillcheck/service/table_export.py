"""Saving a table the app exported. The page asks where with the system's save dialog; this writes the file."""
from __future__ import annotations

from pathlib import Path

from .protocol import ApiError

# The largest table in the app (permissions, about 1,250 rows) exports to well under 1 MB.
MAX_CSV_CHARS = 20_000_000


def save_csv(path: str, text: str) -> dict:
    """Write `text` as UTF-8 with a byte order mark (so Excel reads accents right), only to an absolute .csv path."""
    target = Path(path)
    if not target.is_absolute():
        raise ApiError("Choose a full path for the exported file")
    if target.suffix.lower() != ".csv":
        raise ApiError("A table can only be saved as a .csv file")
    if not target.parent.is_dir():
        raise ApiError(f"The folder {target.parent} doesn't exist")
    if target.is_dir():
        raise ApiError(f"{target} is a folder")
    if len(text) > MAX_CSV_CHARS:
        raise ApiError("The table is too large to export")
    data = text.encode("utf-8-sig")
    target.write_bytes(data)
    return {"path": str(target), "bytes": len(data)}
