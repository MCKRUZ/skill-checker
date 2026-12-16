"""Guarded writes of Claude Code's Markdown files (agents, commands, CLAUDE.md, rules): the same care as the
settings writer in switches.py, for text.

A save names the version it was made from (its SHA-256; '' for a file that doesn't exist yet). If the file holds
anything else now, it was changed outside skillcheck meanwhile and nothing is written. The text is checked first
(the caller says how), the bytes it replaces are copied to a backup folder, the new text goes to a temporary file
that replaces the original, and the file is read back. The file keeps its line endings and byte-order mark, so a
small edit stays a small change for git. A file reached through a link is written where the link points, so the
link keeps working. A file that isn't UTF-8 text is never opened for editing, so a save can't garble it.

Set-aside moves a file out of the folder Claude Code reads, into skillcheck's own folder; nothing is deleted.
"""
from __future__ import annotations

import hashlib
import os
import shutil
from collections.abc import Callable
from pathlib import Path

BOM = b"\xef\xbb\xbf"


class TextFileError(Exception):
    """A file can't be read, checked or written; the message says why in plain words."""


def read_bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as e:
        raise TextFileError(f"{path} can't be read: {e.strerror or e}") from e


def digest(raw: bytes | None) -> str:
    """The version id of a file's bytes; '' when there is no file."""
    return "" if raw is None else hashlib.sha256(raw).hexdigest()


def decode(raw: bytes) -> str:
    """The text as an editor shows it: no byte-order mark, line endings as \\n. Raises TextFileError when the
    bytes aren't UTF-8, so they are never shown (and saved) with characters replaced."""
    try:
        return raw.removeprefix(BOM).decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError as e:
        raise TextFileError("It isn't UTF-8 text, so skillcheck won't edit it") from e


def encode(text: str, like: bytes | None) -> bytes:
    """The text in the same form as the file it replaces: its line endings and its byte-order mark."""
    text = text.replace("\r\n", "\n")
    if like is not None and like.count(b"\r\n") * 2 > like.count(b"\n"):
        text = text.replace("\n", "\r\n")
    data = text.encode("utf-8")
    return BOM + data if like is not None and like.startswith(BOM) else data


def write(path: Path, text: str, expect: str, backup: Path,
          check: Callable[[str], None] | None = None) -> tuple[str, str]:
    """Replace the file's text. `expect` is the version the caller saw. `check` raises TextFileError when the
    text isn't fit to save. The bytes replaced are copied to `backup` (a file path). Returns the versions
    (before, after)."""
    path = path.resolve()
    raw = read_bytes(path)
    _expect(path, raw, expect)
    if raw is not None:
        decode(raw)
    if check:
        check(text.replace("\r\n", "\n"))
    return _replace(path, raw, encode(text, raw), backup)


def restore(path: Path, data: bytes, expect: str, backup: Path) -> tuple[str, str]:
    """Put exact bytes back (Undo), when the file is still the version the caller expects."""
    path = path.resolve()
    raw = read_bytes(path)
    _expect(path, raw, expect)
    return _replace(path, raw, data, backup)


def _expect(path: Path, raw: bytes | None, expect: str) -> None:
    if digest(raw) != expect:
        raise TextFileError(f"{path} was changed outside skillcheck since it was opened, so nothing was written; "
                            "open it again to see the change")


def _replace(path: Path, raw: bytes | None, data: bytes, backup: Path) -> tuple[str, str]:
    if raw is not None:
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(raw)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".skillcheck-tmp")
    try:
        tmp.write_bytes(data)
        if raw is not None:
            shutil.copymode(path, tmp)
        if read_bytes(path) != raw:
            raise TextFileError(f"Another program was writing {path} at the same moment; nothing was changed, "
                                "try again")
        os.replace(tmp, path)
    except OSError as e:
        raise TextFileError(f"{path} can't be written: {e.strerror or e}") from e
    finally:
        tmp.unlink(missing_ok=True)
    if read_bytes(path) != data:
        raise TextFileError(f"{path} didn't keep the change; the copy from before is {backup}")
    return digest(raw), digest(data)


def move(source: Path, target: Path, expect: str) -> None:
    """Move a file (set aside, or put back) when it is still the version the caller saw and nothing is at the
    target. The target's folder is created."""
    if not source.is_file():
        raise TextFileError(f"{source} isn't there any more, so nothing was moved")
    if digest(read_bytes(source)) != expect:
        raise TextFileError(f"{source} was changed outside skillcheck since it was opened, so nothing was moved")
    if target.exists():
        raise TextFileError(f"{target} already exists, so nothing was moved")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(source, target)
    except OSError as e:
        raise TextFileError(f"{source} can't be moved: {e.strerror or e}") from e
