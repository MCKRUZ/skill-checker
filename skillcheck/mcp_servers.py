"""Every tool (MCP) server Claude Code can start on this machine, and whether it starts in each project.

Where servers are defined (code.claude.com/docs/en/mcp.md):
  * user scope: ~/.claude.json "mcpServers", in every project;
  * local scope: ~/.claude.json "projects"[<path>]."mcpServers", in that project only;
  * project scope: <project>/.mcp.json "mcpServers", shared through the repo, in that project once approved;
  * plugins: each installed plugin's servers, named "plugin:<plugin>:<server>", wherever the plugin is on.
claude.ai connectors come from the account at run time and are not on disk, so they are not listed.

When one name is defined at several scopes, a project uses the whole entry from the most specific one (local, then
project, then user); the others are "shadowed" there. A project's copy counts only once approved there: while it
waits for approval, or after a reject, the project uses the user's copy. Measured on Claude Code 2.1.329 with
`claude mcp get` and `claude mcp list` against a throwaway home:
  * "projects"[<path>]."disabledMcpServers" turns a server of any scope off in that project ("Disabled for this
    project"), project servers included;
  * a project server is approved by enableAllProjectMcpServers or by enabledMcpjsonServers, and rejected by
    disabledMcpjsonServers, in the user's settings.json, the project's settings.json (only once the folder is
    trusted), its settings.local.json, or the project's entry in ~/.claude.json (where older versions kept them).
    A reject anywhere wins; a server in no list waits for approval.

Nothing here starts a server or runs `claude mcp`, which connects to every server it reports on.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from . import claude_code, plugin_details, switches
from .claude_code import _read_json, project_key
from .shared_reads import shared

ON, OFF, PENDING, REJECTED, SHADOWED, PLUGIN_OFF = "on", "off", "pending", "rejected", "shadowed", "plugin_off"
SCOPES = ("local", "project", "user", "plugin")   # most specific first
DISABLED = "disabledMcpServers"
APPROVED, REJECTS, APPROVE_ALL = "enabledMcpjsonServers", "disabledMcpjsonServers", "enableAllProjectMcpServers"
NO_APPROVALS: tuple[frozenset, frozenset, bool] = (frozenset(), frozenset(), False)


def _frozen(spec: dict) -> Mapping:
    return MappingProxyType({k: (tuple(v) if isinstance(v, list) else v) for k, v in spec.items()})


def _names(value) -> list[str]:
    return sorted(str(k) for k in value) if isinstance(value, dict) else []


@dataclass(frozen=True)
class Server:
    name: str                   # the name Claude Code uses, e.g. "github" or "plugin:design:figma"
    scope: str                  # "user" | "local" | "project" | "plugin"
    spec: Mapping               # its config as written; env and header values never leave the engine
    source: Path                # the file that defines it
    project: Path | None = None  # set for local and project scope, and for a plugin installed for one project
    plugin: str = ""            # the plugin's id, for scope "plugin"

    @property
    def key(self) -> str:
        """Stable identity: one name can be defined at several scopes and in several projects."""
        where = project_key(self.project) if self.project else ""
        return f"{self.scope}|{where}|{self.plugin}|{self.name}"

    @property
    def transport(self) -> str:
        kind = self.spec.get("type")
        return kind if isinstance(kind, str) and kind else ("http" if self.spec.get("url") else "stdio")

    def public(self) -> dict:
        """What the app may show: names of env variables and headers, never their values."""
        url = self.spec.get("url")
        return {
            "key": self.key, "name": self.name, "scope": self.scope, "plugin": self.plugin,
            "project": str(self.project) if self.project else None, "source": str(self.source),
            "transport": self.transport, "command": self.spec.get("command") if not url else None,
            "args": [str(a) for a in self.spec.get("args") or () if isinstance(a, (str, int, float))],
            "url": url if isinstance(url, str) else None,
            "env_names": _names(self.spec.get("env")), "header_names": _names(self.spec.get("headers")),
            "always_load": self.spec.get("alwaysLoad") is True,
        }


@dataclass(frozen=True)
class Inventory:
    servers: tuple[Server, ...]
    projects: tuple[Path, ...]
    _entries: Mapping[str, dict] = field(repr=False)     # project key -> merged ~/.claude.json entry
    _raw_keys: Mapping[str, str] = field(repr=False)     # project key -> the key ~/.claude.json uses
    _plugins_on: Mapping[tuple[str, str], bool] = field(repr=False)
    _approvals: Mapping[str, tuple[frozenset, frozenset, bool]] = field(repr=False)
    # project_key() asks the disk for each folder's real path; one inventory asks once per folder.
    _keys: dict[Path, str] = field(default_factory=dict, repr=False, compare=False)
    _labels: dict[Path, str] = field(default_factory=dict, repr=False, compare=False)

    def _pk(self, path: Path) -> str:
        key = self._keys.get(path)
        if key is None:
            key = self._keys[path] = project_key(path)
        return key

    def label(self, project: Path) -> str:
        """The project's display name, told apart from every other project's (claude_code.project_labels)."""
        if not self._labels:
            self._labels.update(claude_code.project_labels(self.projects))
        return self._labels.get(project) or claude_code.project_label(project)

    def project_entry_key(self, project: Path) -> str:
        """The key under which ~/.claude.json keeps this project (new projects: its path with forward slashes)."""
        return self._raw_keys.get(self._pk(project)) or Path(project).resolve().as_posix()

    def disabled(self, project: Path) -> tuple[str, ...]:
        return tuple(self._entries.get(self._pk(project), {}).get(DISABLED) or ())

    def applies(self, server: Server, project: Path) -> bool:
        return server.project is None or self._pk(server.project) == self._pk(project)

    def state(self, server: Server, project: Path, ignore_off: bool = False) -> str | None:
        """Whether the server starts in the project, and if not why; None where it isn't defined at all.
        `ignore_off`: as it would be with the server taken off the project's off list."""
        if not self.applies(server, project):
            return None
        if server.scope in ("user", "local", "project") and self._beaten(server, project):
            return SHADOWED
        if server.scope == "plugin" and not self._plugins_on.get((server.plugin, self._pk(project))):
            return PLUGIN_OFF
        approved, rejected, approve_all = self._approvals.get(self._pk(project), NO_APPROVALS)
        shared = server.scope == "project"
        if shared and server.name in rejected:
            return REJECTED
        if not ignore_off and server.name in self.disabled(project):
            return OFF
        if shared and not (approve_all or server.name in approved):
            return PENDING
        return ON

    def winner(self, name: str, project: Path) -> Server | None:
        """The definition of `name` the project loads (plugin servers have names of their own). A project's copy
        competes only once approved there."""
        defined = [s for s in self.servers if s.name == name and s.scope != "plugin" and self.applies(s, project)
                   and (s.scope != "project" or self._approved(s, project))]
        return min(defined, key=lambda s: SCOPES.index(s.scope), default=None)

    def _approved(self, server: Server, project: Path) -> bool:
        approved, rejected, approve_all = self._approvals.get(self._pk(project), NO_APPROVALS)
        return server.name not in rejected and (approve_all or server.name in approved)

    def _beaten(self, server: Server, project: Path) -> bool:
        """A more specific copy loads instead (an unapproved project copy is beaten only by a local one)."""
        won = self.winner(server.name, project)
        return won is not None and won is not server and SCOPES.index(won.scope) < SCOPES.index(server.scope)


def _entries(data: dict) -> tuple[dict[str, dict], dict[str, str]]:
    """Each project's entry, merged across spellings of its path, and the spelling to write back under."""
    merged: dict[str, dict] = {}
    raw: dict[str, str] = {}
    for key, entry in (data.get("projects") or {}).items():
        if not isinstance(entry, dict):
            continue
        pk = project_key(Path(key))
        if pk not in raw or ("/" in key and "/" not in raw[pk]):
            raw[pk] = key
        into = merged.setdefault(pk, {})
        for k, v in entry.items():
            if isinstance(v, list) and isinstance(into.get(k), list):
                into[k] = into[k] + [x for x in v if x not in into[k]]
            else:
                into.setdefault(k, v)
    return merged, raw


def _listed(config: object) -> dict:
    """A config's mcpServers, or nothing when the file holds something other than a table of servers."""
    servers = config.get("mcpServers") if isinstance(config, dict) else None
    return servers if isinstance(servers, dict) else {}


def _defined(home: Path, data: dict, projects: list[Path], entries: dict[str, dict]) -> list[Server]:
    config = home / ".claude.json"
    out = [Server(n, "user", _frozen(s), config) for n, s in _listed(data).items() if isinstance(s, dict)]
    for p in projects:
        local = _listed(entries.get(project_key(p), {}))
        out += [Server(n, "local", _frozen(s), config, p) for n, s in local.items() if isinstance(s, dict)]
        shared = _listed(_read_json(p / ".mcp.json"))
        out += [Server(n, "project", _frozen(s), p / ".mcp.json", p) for n, s in shared.items() if isinstance(s, dict)]
    return out


def _plugin_servers(home: Path, projects: list[Path], keys: dict[Path, str]
                    ) -> tuple[list[Server], dict[tuple[str, str], bool]]:
    snap = switches.Snapshot(home, projects)
    servers, on = [], {}
    for plugin in claude_code.plugins(home):
        manifest = _read_json(plugin.install / ".claude-plugin" / "plugin.json")
        short = plugin.id.partition("@")[0]
        for name, spec in plugin_details.server_specs(plugin.install, manifest).items():
            servers.append(Server(f"plugin:{short}:{name}", "plugin", _frozen(spec),
                                  plugin.install / ".mcp.json", plugin.project, plugin.id))
        for p in projects:
            on[(plugin.id, keys[p])] = snap.effective(p, switches.PLUGINS, plugin.id,
                                                             plugin.on_by_default()) is True
    return servers, on


def _approvals(home: Path, p: Path, entry: dict) -> tuple[frozenset, frozenset, bool]:
    trusted = entry.get("hasTrustDialogAccepted") is True
    files = [switches.user_file(home), p / ".claude" / switches.LOCAL] + (
        [p / ".claude" / switches.SHARED] if trusted else [])
    sources = [_read_json(f) for f in files] + [entry]
    lists = lambda key: frozenset(n for s in sources for n in (s.get(key) or []) if isinstance(n, str))
    return lists(APPROVED), lists(REJECTS), any(s.get(APPROVE_ALL) is True for s in sources[:-1])


@shared
def inventory(home: Path) -> Inventory:
    """Read every server definition and switch once. A file that can't be parsed counts as defining nothing."""
    data = _read_json(home / ".claude.json")
    projects = claude_code.projects(home)
    entries, raw = _entries(data)
    keys = {p: project_key(p) for p in projects}
    plugin_servers, plugins_on = _plugin_servers(home, projects, keys)
    approvals = {keys[p]: _approvals(home, p, entries.get(keys[p], {})) for p in projects}
    return Inventory(tuple(_defined(home, data, projects, entries) + plugin_servers), tuple(projects),
                     MappingProxyType(entries), MappingProxyType(raw), MappingProxyType(plugins_on),
                     MappingProxyType(approvals), dict(keys))
