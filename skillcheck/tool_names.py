"""Tools a skill names that this computer no longer has.

What this computer has comes from Claude Code's own session logs: every session logs the full list of tools it was
given (see session_stats). A tool seen in the last RECENT_DAYS is here now; one seen only before that is gone. Tool
servers set up for some projects only come from mcp_servers. A word is judged only if it is a name the logs once
held, so ordinary words in backticks are never flagged.

What this can't see: a name that never reached the logs, such as a gateway retired before they begin. For those the
owner keeps a list of retired names in Settings, looked for in the instructions themselves (SKILL.md) only.
Every finding is worth a look, never a verdict: it depends on this computer, and can go stale."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Iterable, Mapping

RECENT_DAYS = 14
MAX_PROBLEMS = 50      # per skill: past this the skill needs a rewrite, not a longer list
MIN_NAME = 6                # characters a bare name needs, once squeezed, before it is judged at all
FULL_RE = re.compile(r"mcp__([A-Za-z0-9_.-]+?)__([A-Za-z0-9_*-]*)")
TICKED_RE = re.compile(r"`([A-Za-z][A-Za-z0-9_-]{2,79})`")


def squeeze(name: str) -> str:
    """One spelling for the many a name is written in: sequential_thinking, sequential-thinking, sequentialthinking;
    claude_ai_Notion and "claude.ai Notion"; plugin:x:y and plugin_x_y."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _parts(full: str) -> tuple[str, str]:
    """A tool's server and its own name: ("", name) for one of Claude Code's own tools."""
    if full.startswith("mcp__") and full.count("__") >= 2:
        server, _, tool = full[5:].partition("__")
        return server, tool
    return "", full


@dataclass(frozen=True)
class ServerDef:
    name: str
    project: str            # "" when set up for every project, else the project's label


@dataclass(frozen=True)
class Problem:
    rule: str
    name: str               # as the skill writes it
    title: str
    message: str
    remediation: str
    file: str
    line: int | None


@dataclass(frozen=True)
class KnownTools:
    recent: frozenset[str]                  # full names seen lately
    older: Mapping[str, str]                # full name -> last seen, for names not seen lately
    recent_short: Mapping[str, frozenset[str]]   # squeezed own name -> squeezed servers offering it now
    older_short: Mapping[str, str]          # squeezed own name -> a full name it had, gone now
    recent_servers: frozenset[str]          # squeezed
    older_servers: Mapping[str, str]        # squeezed server -> last seen
    configured: frozenset[str]              # squeezed servers set up on this computer
    project_only: Mapping[str, tuple[str, ...]]  # squeezed server -> the only projects it is set up for
    retired: tuple[str, ...]

    @classmethod
    def build(cls, seen: Mapping[str, str], servers_seen: Mapping[str, str], servers: Iterable[ServerDef],
              retired: Iterable[str], now: datetime) -> KnownTools:
        cutoff = (now - timedelta(days=RECENT_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
        recent = frozenset(n for n, at in seen.items() if at >= cutoff)
        recent_short: dict[str, set[str]] = {}
        for n in recent:
            server, tool = _parts(n)
            recent_short.setdefault(squeeze(tool), set()).add(squeeze(server))
        recent_servers = {squeeze(_parts(n)[0]) for n in recent if _parts(n)[0]}
        recent_servers |= {squeeze(s) for s, at in servers_seen.items() if at >= cutoff}
        # Only tool-server tools can be gone. The logs list just the tools that load on demand, so one of Claude
        # Code's own that became always loaded stops being listed while it is still there.
        older = {n: at for n, at in seen.items() if n not in recent and _parts(n)[0]}
        older_short = {squeeze(_parts(n)[1]): n for n in sorted(older) if squeeze(_parts(n)[1]) not in recent_short}
        older_servers: dict[str, str] = {}
        for n, at in [*((_parts(n)[0], at) for n, at in older.items()), *servers_seen.items()]:
            s = squeeze(n)
            if s and s not in recent_servers:
                older_servers[s] = max(at, older_servers.get(s, ""))
        where: dict[str, set[str]] = {}
        for d in servers:
            where.setdefault(squeeze(d.name), set()).add(d.project)
        return cls(recent=recent, older=older,
                   recent_short={k: frozenset(v) for k, v in recent_short.items()}, older_short=older_short,
                   recent_servers=frozenset(recent_servers), older_servers=older_servers,
                   configured=frozenset(where),
                   project_only={s: tuple(sorted(p)) for s, p in where.items() if "" not in p},
                   retired=tuple(r for r in retired if r))


def _day(at: str) -> str:
    return at[:10]


def _line(text: str, name: str) -> int | None:
    at = text.find(name)
    return text.count("\n", 0, at) + 1 if at >= 0 else None


class _Judge:
    def __init__(self, known: KnownTools, everywhere: bool) -> None:
        self.k = known
        self.everywhere = everywhere

    def full(self, written: str, server: str, tool: str) -> tuple[str, str] | None:
        """(rule, what to say) for a full tool name, or None when it is fine or can't be judged."""
        k, s = self.k, squeeze(server)
        if written in k.recent or s in k.recent_servers:
            return self._projects(written, {s})
        moved = self._moved(s, tool)
        if moved:
            return "tool-renamed", (f"`{written}` is now `{moved}`: every tool its server had is now on one other "
                                    "server, so the server was renamed.")
        if written in k.older or s in k.older_servers:
            last = k.older.get(written) or k.older_servers.get(s, "")
            return "tool-gone", _gone(written, "a tool", last)
        if s in k.configured:
            return self._projects(written, {s})
        return ("tool-no-server", f"`{written}` comes from the {server} tool server, which isn't set up on this "
                                  "computer and never appeared in your sessions.")

    def _moved(self, server: str, tool: str) -> str | None:
        """The tool's new full name when every tool its old server had now sits on one other server: the server was
        renamed, as claude.ai connectors are. One shared tool name proves nothing, so it takes two."""
        had = {squeeze(_parts(n)[1]) for n in self.k.older if squeeze(_parts(n)[0]) == server}
        if len(had) < 2 or squeeze(tool) not in had:
            return None
        now: dict[str, dict[str, str]] = {}
        for n in self.k.recent:
            srv, t = _parts(n)
            if srv:
                now.setdefault(srv, {})[squeeze(t)] = n
        hits = [tools[squeeze(tool)] for tools in now.values() if had <= tools.keys()]
        return hits[0] if len(hits) == 1 else None

    def bare(self, written: str) -> tuple[str, str] | None:
        k, n = self.k, squeeze(written)
        if len(n) < MIN_NAME:
            return None
        if n in k.recent_short or n in k.recent_servers:
            return self._projects(written, set(k.recent_short.get(n, ())) | ({n} if n in k.recent_servers else set()))
        if n in k.older_short:
            full = k.older_short[n]
            return "tool-gone", _gone(written, f"the tool {full}", k.older.get(full, ""))
        if n in k.older_servers:
            return "tool-gone", _gone(written, f"the {written} tool server", k.older_servers[n])
        return None

    def _projects(self, written: str, servers: set[str]) -> tuple[str, str] | None:
        """A skill that loads everywhere, leaning on a tool set up for some projects only."""
        servers.discard("")
        if not self.everywhere or not servers or not all(s in self.k.project_only for s in servers):
            return None
        projects = sorted({p for s in servers for p in self.k.project_only[s]})
        return ("tool-one-project", f"`{written}` comes from a tool server set up only for {', '.join(projects)}. "
                                    "This skill loads in every project, so elsewhere Claude won't find it.")


TEXT = {
    "tool-gone": ("Names a tool you no longer have",
                  "Remove it from the instructions, or name the tool that does the job now. If you still use it, "
                  "mark this as checked."),
    "tool-renamed": ("Names a tool by its old name", "Use the new name."),
    "tool-no-server": ("Names a tool from a server that isn't here",
                       "Set the server up, or remove the tool from the instructions."),
    "tool-one-project": ("Names a tool that works in only some projects",
                         "Set the server up for every project, or keep the skill in the project that has it."),
    "retired-name": ("Mentions something you've retired", "Change the instructions to name what you use now."),
}


def _gone(written: str, what: str, last: str) -> str:
    when = f"until {_day(last)}" if last else "before"
    return (f"`{written}` was {what} in your sessions {when}, and no session in the last {RECENT_DAYS} days had it. "
            "Claude will look for it, then work around it.")


def _names(text: str) -> list[tuple[str, str, str] | str]:
    """Full tool names as (written, server, tool), and bare names in backticks, in the order they appear."""
    found: list[tuple[str, str, str] | str] = [(m[0], m[1], m[2]) for m in FULL_RE.finditer(text)]
    found += [m[1] for m in TICKED_RE.finditer(text) if not m[1].startswith("mcp__")]
    return found


def problems(files: Mapping[str, str], known: KnownTools, everywhere: bool) -> list[Problem]:
    """`files`: the skill's instruction files by name, SKILL.md first. `everywhere`: whether the skill loads in every
    project. Each name is reported once, where it first appears."""
    judge = _Judge(known, everywhere)
    out: list[Problem] = []
    done: set[str] = set()
    for file, text in files.items():
        for name in _names(text):
            written = name[0] if isinstance(name, tuple) else name
            if written in done:
                continue
            done.add(written)
            said = judge.full(*name) if isinstance(name, tuple) else judge.bare(name)
            if said:
                title, todo = TEXT[said[0]]
                out.append(Problem(said[0], written, title, said[1], todo, file, _line(text, written)))
                if len(out) == MAX_PROBLEMS:
                    return out
    skill_md = files.get("SKILL.md", "")
    for name in known.retired:
        m = re.search(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", skill_md, re.I)
        if m:
            title, todo = TEXT["retired-name"]
            out.append(Problem("retired-name", name, title,
                               f"The instructions mention {m[0]}, which you listed as retired in skillcheck's "
                               "Settings.",
                               todo, "SKILL.md", skill_md.count("\n", 0, m.start()) + 1))
    return out
