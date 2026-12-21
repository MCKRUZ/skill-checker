"""The engine's Your setup requests: the page, and its safe fixes. A fix is only ever one of the switches skillcheck
already has (a hook, a tool server, a plugin) or the connector switch, each previewed first and undone the same way
as on its own page."""
from __future__ import annotations

from typing import Any, Callable

from .connector_switch import ConnectorSwitch
from .protocol import ApiError
from .setup_view import CHECKS, SetupView
from .skill_switch import EVERYWHERE

FIX_KINDS = ("hook_off", "connector_off", "server_off", "plugin_off")


def _text(p: dict, key: str) -> str:
    value = p.get(key)
    if not isinstance(value, str) or not value:
        raise ApiError(f"Missing {key}")
    return value


class SetupApi:
    def __init__(self, view: SetupView, connectors: ConnectorSwitch, settings, hooks, servers, switches) -> None:
        self.view = view
        self.connectors = connectors
        self.settings = settings
        self.hooks = hooks          # Hooks
        self.servers = servers      # McpApi
        self.switches = switches    # SwitchApi

    def handlers(self) -> dict[str, Callable[[dict], Any]]:
        return {
            "setup.view": lambda p: self.view.view(list(self.settings.get("setup_off"))),
            "setup.checks": lambda p: [{"id": k, "title": t} for k, t in CHECKS],
            "setup.preview": self.preview,
            "setup.fix": self.fix,
            "connectors.preview": lambda p: self.connectors.preview(_text(p, "name"), _text(p, "action")),
            "connectors.apply": lambda p: self.connectors.apply(_text(p, "name"), _text(p, "action")),
        }

    @staticmethod
    def _kind(p: dict) -> dict:
        fix = p.get("fix")
        if not isinstance(fix, dict) or fix.get("kind") not in FIX_KINDS:
            raise ApiError("Unknown fix")
        return fix

    def preview(self, p: dict) -> dict:
        """What the fix will change, in the words its own page uses; nothing is written."""
        fix = self._kind(p)
        kind = fix["kind"]
        if kind == "connector_off":
            return self.connectors.preview(_text(fix, "name"), "off")
        if kind == "server_off":
            return self.servers.switch.preview(_text(fix, "key"), "off", EVERYWHERE)
        if kind == "plugin_off":
            return self.switches.plugins.preview(_text(fix, "id"), "off", EVERYWHERE)
        return {"allowed": True, "reason": "", "notes": ["Put it back from the Hooks page at any time."],
                "steps": [f"Take this {_text(fix, 'event')} hook out of {_text(fix, 'file')}; skillcheck keeps it."]}

    def fix(self, p: dict) -> dict:
        """Make the change. Hooks and connectors are written now; servers and plugins run as a job, like their
        own pages. The result names the change so the page can offer Undo."""
        fix = self._kind(p)
        kind = fix["kind"]
        if kind == "connector_off":
            done = self.connectors.apply(_text(fix, "name"), "off")
            return {"undo": {"route": "switch.undo", "change_id": done["changes"][0]["id"]}}
        if kind == "hook_off":
            group, index = fix.get("group"), fix.get("index")
            if not isinstance(group, int) or not isinstance(index, int):
                raise ApiError("Missing hook place")
            done = self.hooks.turn_off(_text(fix, "file"), _text(fix, "event"), group, index, _text(fix, "version"))
            return {"undo": {"route": "hooks.undo", "change_id": done["change_id"]}}
        if kind == "server_off":
            return {"job": self.servers.apply({"key": _text(fix, "key"), "action": "off", "scope": EVERYWHERE})}
        return {"job": self.switches.plugin_apply({"plugin_id": _text(fix, "id"), "turn": "off",
                                                   "scope": EVERYWHERE})}
