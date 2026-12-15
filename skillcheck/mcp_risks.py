"""Notes about one tool server's own config, in two levels:

  * problem: needs Matt's attention now. A secret written in the command line or URL (anyone who reads the config
    file, a screenshot or a shared repo has it). Env values are where secrets belong, so they are not flagged.
  * review: worth knowing, shown on the server's row only. A package that npx/uvx fetches fresh on every start,
    so its code can change without anyone looking; a remote server reached over plain http.

Secrets spotted here are also masked wherever the app shows a command or URL.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from .mcp_servers import Server

PROBLEM, REVIEW = "problem", "review"
MASK = "••••••"

_KNOWN = re.compile(r"(sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
                    r"|xox[abposr]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}|eyJ[\w-]{20,}\.[\w-]+\.[\w-]+)")
_SECRET_NAME = r"(?:api[-_]?key|token|secret|password|passwd|auth|access[-_]?key|client[-_]?secret)"
_OPTION = re.compile(rf"^(--?[\w-]*{_SECRET_NAME}[\w-]*)(=)(.+)$", re.I)
_FLAG = re.compile(rf"^--?[\w-]*{_SECRET_NAME}[\w-]*$", re.I)
_QUERY = re.compile(rf"([?&][\w-]*{_SECRET_NAME}[\w-]*=)([^&#]+)", re.I)
_RUNNERS = {"npx": "npm", "bunx": "npm", "pnpx": "npm", "uvx": "uv"}
# A value that names where the secret lives, not the secret: ${VAR}, $VAR, %VAR% or a bare NAME_LIKE_THIS
# (an environment variable or a vault entry, looked up when the server starts).
_REFERENCE = re.compile(r"^(?:\$\{\w+\}|\$\w+|%\w+%|[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)$")


def _secret_args(args: list[str]) -> set[int]:
    """Indexes of arguments that are, or carry, a secret value."""
    found = set()
    for i, a in enumerate(args):
        option = _OPTION.match(a)
        if _KNOWN.search(a) or (option and not _REFERENCE.match(option.group(3))):
            found.add(i)
        elif _FLAG.match(a) and i + 1 < len(args) and not args[i + 1].startswith("-") \
                and (_KNOWN.search(args[i + 1]) or not _REFERENCE.match(args[i + 1])):
            found.add(i + 1)
    return found


def _mask_arg(a: str) -> str:
    m = _OPTION.match(a)
    return f"{m.group(1)}={MASK}" if m else _KNOWN.sub(MASK, a) if _KNOWN.search(a) else MASK


def _mask_url(url: str) -> str:
    return _KNOWN.sub(MASK, _QUERY.sub(lambda m: m.group(0) if _REFERENCE.match(m.group(2)) else m.group(1) + MASK,
                                       url))


def masked(public: dict) -> dict:
    """The server as the app shows it, with every secret spotted in its arguments or URL masked."""
    args = list(public.get("args") or [])
    hidden = _secret_args(args)
    url = public.get("url")
    return {**public, "args": [_mask_arg(a) if i in hidden else a for i, a in enumerate(args)],
            "url": _mask_url(url) if isinstance(url, str) else url}


def scrub(text: str, public: dict) -> str:
    """Text the server printed (an error), with every secret spotted in its arguments or URL masked, and any text
    shaped like a known key."""
    args = list(public.get("args") or [])
    for i in _secret_args(args):
        option = _OPTION.match(args[i])
        value = option.group(3) if option else args[i]
        if len(value) >= 4:
            text = text.replace(value, MASK)
    for m in _QUERY.finditer(public.get("url") or ""):
        if not _REFERENCE.match(m.group(2)) and len(m.group(2)) >= 4:
            text = text.replace(m.group(2), MASK)
    return _KNOWN.sub(MASK, text)


def _runner(command: str) -> str:
    base = re.split(r"[\\/]", command)[-1].lower()
    return _RUNNERS.get(base.removesuffix(".cmd").removesuffix(".exe"), "")


def _package(args: list[str]) -> str:
    return next((a for a in args if a and not a.startswith("-")), "")


def _unpinned(kind: str, package: str) -> bool:
    if not package:
        return False
    if kind == "uv":
        return "==" not in package
    version = (package[1:] if package.startswith("@") else package).partition("@")[2]
    return not version or version in ("latest", "next")


def _plain_http(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "http" and (parts.hostname or "") not in ("localhost", "127.0.0.1", "::1")


def notes(server: Server) -> list[dict]:
    p = server.public()
    args, url, out = p["args"], p["url"] or "", []
    if _secret_args(args) or (url and _mask_url(url) != url):
        out.append({"level": PROBLEM, "code": "secret_in_config",
                    "text": "A key or password is written in its command line or address, where anyone who reads "
                            "the config file sees it. Move it into an environment variable."})
    kind = _runner(p["command"] or "")
    if kind and _unpinned(kind, _package(args)):
        out.append({"level": REVIEW, "code": "unpinned_package",
                    "text": f"Fetches the latest {_package(args)} on every start, so its code can change without "
                            "anyone looking. Pin a version to control updates."})
    if url and _plain_http(url):
        out.append({"level": REVIEW, "code": "plain_http",
                    "text": "Reached over plain http, so what it sends and receives isn't encrypted."})
    return out
