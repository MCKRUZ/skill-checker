"""What this computer's tools are, for the tool-name check (tool_names): from the session logs the app has read, the
tool servers set up here, and the names Matt retired in Settings. Also the Your setup item that runs the same check on
every installed skill."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from .. import claude_code, mcp_servers
from ..adapters.builtin import read_text
from ..tool_names import RECENT_DAYS, KnownTools, ServerDef, problems
from .session_facts import SessionFacts
from .settings import Settings
from .setup_checks import GOOD, UNKNOWN, WARN, item


def known_tools(facts: SessionFacts, user_home: Path, settings: Settings) -> KnownTools | None:
    """None until a whole read of the logs has finished: from part of them, a tool used this week can look gone."""
    seen = facts.tools_seen() if facts.caught_up() else {}
    if not seen:
        return None
    defs = [ServerDef(s.name, claude_code.project_label(s.project) if s.project else "")
            for s in mcp_servers.inventory(user_home).servers]
    return KnownTools.build(seen, facts.servers_seen(), defs, settings.get("retired_tools"),
                            datetime.now(timezone.utc))


def setup_item(known: KnownTools | None, skills: list[dict]) -> dict:
    """`skills`: the Skills page's list. Synced claude.ai skills are left out: they are written for many setups."""
    title = "Skills that name tools you don't have"
    why = (f"A skill that tells Claude to use a tool it doesn't have sends Claude looking for it, then working "
           f"around it. 'Don't have' means no session in the last {RECENT_DAYS} days had it.")
    if known is None:
        return item("missing_tools", "skills", title, UNKNOWN, "Your session logs aren't fully read yet", why,
                    link="/skills")
    rows = []
    for s in skills:
        if s.get("via") == "claude_ai" or not s.get("path"):
            continue
        text = read_text(Path(s["path"]) / "SKILL.md")
        found = problems({"SKILL.md": text}, known, everywhere=s.get("applies", "global") != "project") if text else []
        if found:
            rows.append({"name": s["name"], "tools": [p.name for p in found], "why": found[0].title,
                         "board_id": s.get("board_id"), "project": s.get("project_name", "")})
    rows.sort(key=lambda r: (-len(r["tools"]), r["name"]))
    state = WARN if rows else GOOD
    value = f"{len(rows)} skill{'s' if len(rows) != 1 else ''} name tools you don't have" if rows else "None found"
    return item("missing_tools", "skills", title, state, value, why,
                "Open each skill and change its instructions, or bring the tool back if you still need it.",
                link="/skills", rows=rows)
