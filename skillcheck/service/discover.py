"""Find & import: search the public skills.sh directory.

skills.sh's documented API needs a Vercel OIDC token; its site search endpoint (/api/search) is public and is what
this uses. It is not part of the documented API, so a change on their side shows up as a clear error here rather
than as empty results.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

from .protocol import ApiError

SEARCH_URL = "https://skills.sh/api/search?q={q}"


def search_skills_sh(query: str, limit: int = 40) -> list[dict]:
    query = query.strip()
    if len(query) < 2:
        raise ApiError("Type at least two characters to search")
    if os.environ.get("SKILLCHECK_OFFLINE") == "1":
        raise ApiError("Offline mode is on (SKILLCHECK_OFFLINE=1)")
    req = urllib.request.Request(SEARCH_URL.format(q=urllib.parse.quote(query)),
                                 headers={"User-Agent": "skillcheck", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        raise ApiError(f"skills.sh search returned HTTP {e.code}") from e
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise ApiError(f"skills.sh search failed: {e}") from e
    skills = data.get("skills") if isinstance(data, dict) else None
    if not isinstance(skills, list):
        raise ApiError("skills.sh search answered in an unexpected format (their site API may have changed)")
    out = []
    for s in skills[:limit]:
        if not isinstance(s, dict) or not s.get("source") or not s.get("skillId"):
            continue
        out.append({"source": str(s["source"]), "skill": str(s["skillId"]), "name": str(s.get("name") or s["skillId"]),
                    "installs": int(s.get("installs") or 0),
                    "url": f"https://skills.sh/{s['source']}/{s['skillId']}"})
    return out
