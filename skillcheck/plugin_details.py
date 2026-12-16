"""What one installed plugin is and what it adds to Claude Code, read from its own files.

Sources, all optional (a plugin may ship none of them): its manifest (.claude-plugin/plugin.json), Claude Code's
install record (plugins/installed_plugins.json), the marketplace listing it came from
(plugins/marketplaces/<market>/.claude-plugin/marketplace.json, or a synced plugin's <folder>.meta.json), and the
plugin's folders: skills, commands/*.md, agents/*.md, hooks (hooks/hooks.json or the manifest's "hooks"), and tool
servers (.mcp.json or the manifest's "mcpServers"). A hooks file that lists "modules" instead of hooks is a mod
that changes Claude's interface.
"""
from __future__ import annotations

from pathlib import Path

from . import claude_parts
from .claude_code import Plugin, _plugin_folders, _read_json
from .targets import parse_frontmatter


def _text(v) -> str:
    return v.strip() if isinstance(v, str) else ""


def _front(path: Path) -> dict:
    try:
        return parse_frontmatter(path.read_text(encoding="utf-8-sig", errors="replace"))[0]
    except OSError:
        return {}


def _paths(install: Path, value, default: str) -> list[Path]:
    """The manifest's path or paths for a part (relative to the plugin), plus the part's default folder."""
    listed = [value] if isinstance(value, str) else [v for v in value or [] if isinstance(v, str)]
    return [install / default, *(install / p for p in listed)]


def _markdown(install: Path, manifest: dict, kind: str) -> list[dict]:
    """Commands or agents, named as Claude Code names them inside the plugin (without its prefix). An agent file
    with no name is documentation, not an agent, and isn't listed."""
    out, seen = [], set()
    for part in claude_parts.in_plugin(install, manifest, kind, ""):
        if part.name and part.name not in seen:
            seen.add(part.name)
            out.append({"name": part.name, "description": part.description})
    return sorted(out, key=lambda x: x["name"])


def hook_files(install: Path, manifest: dict) -> list[tuple[Path, dict]]:
    """Each file of the plugin's hooks and what it holds: the manifest's inline "hooks", or hooks/hooks.json plus
    the manifest's path(s)."""
    value = manifest.get("hooks")
    if isinstance(value, dict):
        return [(install / ".claude-plugin" / "plugin.json", value)]
    files = _paths(install, value, "hooks/hooks.json")
    return [(f, _read_json(f)) for f in dict.fromkeys(files) if f.is_file()]


def _hooks(install: Path, manifest: dict) -> tuple[list[dict], bool]:
    """Each event the plugin hooks, the tools or patterns it matches, and how many handlers; and whether it is a mod."""
    events: dict[str, dict] = {}
    mod = False
    for _, data in hook_files(install, manifest):
        mod = mod or bool(data.get("modules"))
        for event, groups in (data.get("hooks") or {}).items() if isinstance(data.get("hooks"), dict) else []:
            e = events.setdefault(event, {"event": event, "matchers": [], "count": 0})
            for g in groups if isinstance(groups, list) else []:
                matcher = _text(g.get("matcher")) if isinstance(g, dict) else ""
                if matcher and matcher not in e["matchers"]:
                    e["matchers"].append(matcher)
                e["count"] += len(g.get("hooks") or []) if isinstance(g, dict) else 0
    return list(events.values()), mod


def server_specs(install: Path, manifest: dict) -> dict[str, dict]:
    """The plugin's tool (MCP) servers as configured: the manifest's "mcpServers" (inline, or path(s) to files),
    then .mcp.json; the first definition of a name wins."""
    found: dict[str, dict] = {}
    value = manifest.get("mcpServers")
    sources: list[dict] = [value] if isinstance(value, dict) else []
    for f in _paths(install, value if isinstance(value, (str, list)) else None, ".mcp.json"):
        data = _read_json(f) if f.is_file() else {}
        inner = data.get("mcpServers")
        sources.append(inner if isinstance(inner, dict) else data)
    for servers in sources:
        for name, spec in servers.items():
            if isinstance(spec, dict) and name not in found:
                found[name] = spec
    return found


def runs(spec: dict) -> str:
    """What a server runs, in one line: its URL, or its command and arguments."""
    args = " ".join(str(a) for a in spec.get("args") or [] if isinstance(a, (str, int)))
    return _text(spec.get("url")) or " ".join(filter(None, [_text(spec.get("command")), args]))


def _servers(install: Path, manifest: dict) -> list[dict]:
    """Tool (MCP) servers: name and what runs, a command line or a URL."""
    return [{"name": name, "runs": runs(spec)} for name, spec in server_specs(install, manifest).items()]


def _record(home: Path, plugin: Plugin) -> dict:
    entries = (_read_json(home / ".claude" / "plugins" / "installed_plugins.json").get("plugins") or {}).get(plugin.id)
    for e in entries if isinstance(entries, list) else [entries] if isinstance(entries, dict) else []:
        if isinstance(e, dict) and Path(str(e.get("installPath", ""))) == plugin.install:
            return e
    return {}


def _listing(home: Path, plugin: Plugin) -> tuple[dict, str]:
    """The marketplace entry for the plugin, and where the marketplace comes from."""
    name, _, market = plugin.id.partition("@")
    if plugin.synced:
        meta = _read_json(plugin.install.with_name(plugin.install.name + ".meta.json"))
        return {}, _text(meta.get("marketplace_name")) or "Claude.ai account"
    plugins = home / ".claude" / "plugins"
    listing = _read_json(plugins / "marketplaces" / market / ".claude-plugin" / "marketplace.json")
    entry = next((p for p in listing.get("plugins") or [] if isinstance(p, dict) and p.get("name") == name), {})
    source = (_read_json(plugins / "known_marketplaces.json").get(market) or {}).get("source") or {}
    return entry, _text(source.get("repo")) or _text(source.get("url")) or market


def _person(v) -> str:
    return _text(v.get("name")) if isinstance(v, dict) else _text(v)


def _url(v) -> str:
    return _text(v.get("url")) if isinstance(v, dict) else _text(v)


def _settings(manifest: dict) -> list[dict]:
    config = manifest.get("userConfig")
    return [{"key": k, "title": _text(v.get("title")) or k, "description": _text(v.get("description"))}
            for k, v in (config.items() if isinstance(config, dict) else []) if isinstance(v, dict)]


def _description(manifest: dict, entry: dict) -> str:
    return _text(manifest.get("description")) or _text(entry.get("description"))


def description(plugin: Plugin, home: Path) -> str:
    """The plugin's one-line description: its manifest's, else its marketplace listing's."""
    return _description(_read_json(plugin.install / ".claude-plugin" / "plugin.json"), _listing(home, plugin)[0])


def details(plugin: Plugin, home: Path) -> dict:
    manifest = _read_json(plugin.install / ".claude-plugin" / "plugin.json")
    record = _record(home, plugin)
    entry, source = _listing(home, plugin)
    name = plugin.id.partition("@")[0]
    skills = []
    for f in _plugin_folders(plugin.install):
        fm = _front(f / "SKILL.md")
        skills.append({"name": _text(fm.get("name")) or f.name, "description": _text(fm.get("description"))})
    commands = _markdown(plugin.install, manifest, claude_parts.COMMANDS)
    agents = _markdown(plugin.install, manifest, claude_parts.AGENTS)
    hooks, mod = _hooks(plugin.install, manifest)
    listed = skills + commands + agents
    return {
        "display_name": _text(manifest.get("displayName")) or _text(entry.get("displayName")) or name,
        "description": _description(manifest, entry),
        "version": _text(manifest.get("version")) or _text(record.get("version")) or _text(entry.get("version")),
        "author": _person(manifest.get("author")) or _person(entry.get("author")),
        "homepage": _url(manifest.get("homepage")) or _url(entry.get("homepage")),
        "repository": _url(manifest.get("repository")),
        "license": _text(manifest.get("license")) or _text(entry.get("license")),
        "keywords": [k for k in manifest.get("keywords") or entry.get("keywords") or entry.get("tags") or []
                     if isinstance(k, str)],
        "category": _text(entry.get("category")),
        "source": source,
        "installed_at": _text(record.get("installedAt")),
        "updated_at": _text(record.get("lastUpdated")),
        "folder": str(plugin.install),
        "skills": skills,
        "commands": commands,
        "agents": agents,
        "hooks": hooks,
        "mod": mod,
        "servers": _servers(plugin.install, manifest),
        "settings": _settings(manifest),
        # Claude Code lists every skill, command and agent by name and description in each session; about four
        # characters to a token. MCP servers add their own tool lists, which only a running server reports.
        "context_tokens": round(sum(len(x["name"]) + len(x["description"]) for x in listed) / 4),
    }
