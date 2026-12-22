"""Profiles: named sets of skill, plugin and MCP server switches for one place. Saving one from what is on now;
applying one changes only what differs, all under one batch that one Undo puts back; a switch that fails part way
puts back the ones already made. Reads and writes a fake home only; the plugin command is a stand-in."""
import json
from pathlib import Path

from skillcheck import switches
from skillcheck.service.protocol import ApiError

from test_claude_code_sources import write_json
from test_switches import FakeJob, SwitchBase

ALL = ["skill", "plugin", "server"]


class ProfilesTest(SwitchBase):
    def setUp(self) -> None:
        super().setUp()
        config = self.home / ".claude.json"
        data = json.loads(config.read_text(encoding="utf-8"))
        write_json(config, {**data, "mcpServers": {"gh": {"command": "gh-mcp"}, "half": {"command": "half-mcp"}}})
        entry = next(k for k in data["projects"] if Path(k) == self.fake.proj_a)
        data = json.loads(config.read_text(encoding="utf-8"))
        data["projects"][entry]["disabledMcpServers"] = ["half"]       # off in one project, on in the others
        write_json(config, data)
        self.call = self.service.handlers()

    def capture(self, name: str = "Now", scope: str = "everywhere", kinds=ALL) -> dict:
        return self.call["profiles.capture"]({"name": name, "scope": scope, "kinds": kinds})

    def set_items(self, profile: dict, items: list) -> dict:
        return self.call["profiles.update"]({"profile_id": profile["id"], "items": items})

    def files(self) -> dict:
        """Each settings file as Claude Code reads it. Taking a server out of a project's off list leaves the list
        empty, which Claude Code reads as no list (the MCP server switch has always done this), so empty off lists
        are dropped here."""
        def read(f: Path):
            if not f.exists():
                return None
            data = json.loads(f.read_text(encoding="utf-8"))
            for entry in data.get("projects", {}).values():
                if entry.get("disabledMcpServers") == []:
                    del entry["disabledMcpServers"]
            return data
        return {str(f): read(f) for f in (switches.user_file(self.home), self.home / ".claude.json",
                                          self.local(self.fake.proj_a))}

    def test_saving_one_from_now_takes_every_switch_with_its_state(self):
        got = self.capture()
        items = {(i["kind"], i["name"]): (i["on"], i["now"]) for i in got["items"]}
        self.assertEqual(items[("skill", "shared")], (True, "on"))
        self.assertEqual(items[("plugin", "off@m")], (False, "off"))
        self.assertEqual([(i["label"], i["on"]) for i in got["items"] if i["kind"] == "server"], [("gh", True)])
        self.assertEqual(got["left_out"], ["half"], "on in some projects and off in others: not guessed")
        self.assertFalse(any(i["change"] for i in got["items"]), "a profile saved from now changes nothing")
        self.assertEqual(got["counts"]["skill"], 3)
        just_plugins = self.capture("Plugins", kinds=["plugin"])
        self.assertEqual({i["kind"] for i in just_plugins["items"]}, {"plugin"})
        with self.assertRaises(ApiError, msg="names are unique, whatever their case"):
            self.capture("now")
        with self.assertRaises(ApiError):
            self.capture("Elsewhere", scope=str(self.tmp / "not-a-project"))

    def test_applying_changes_only_what_differs_and_one_undo_puts_it_all_back(self):
        profile = self.capture()
        gh = next(i for i in profile["items"] if i["kind"] == "server" and i["label"] == "gh")
        wanted = [{**i, "on": False} if (i["kind"], i["name"]) in {("skill", "shared"), ("plugin", "p1@m")} or i is gh
                  else i for i in profile["items"]]
        self.set_items(profile, wanted)
        before = self.files()
        preview = self.call["profiles.preview"]({"profile_id": profile["id"]})
        self.assertEqual([(c["kind"], c["label"]) for c in preview["changes"]],
                         [("skill", "shared"), ("server", "gh"), ("plugin", "p1@m")], "skills, servers, plugins")
        self.assertTrue(all(c["allowed"] and c["steps"] for c in preview["changes"]))
        result = self.service.profiles.run(FakeJob(), profile["id"])
        self.assertEqual(result["changed"], 3)
        self.assertEqual(self.user_settings()[switches.SKILLS], {"shared": "off"})
        self.assertIs(self.user_settings()[switches.PLUGINS]["p1@m"], False)
        self.assertEqual(len(self.claude.calls), 1, "one plugin command, for the one plugin that differs")
        after = self.call["profiles.get"]({"profile_id": profile["id"]})
        self.assertFalse(any(i["change"] for i in after["items"]))
        self.assertEqual(after["last_batch"], result["batch"])
        rows = self.service.store.all("SELECT batch FROM switch_changes")
        self.assertTrue(rows and all(r["batch"] == result["batch"] for r in rows), "all under one batch")
        with self.assertRaises(ApiError, msg="nothing differs now"):
            self.service.profiles.run(FakeJob(), profile["id"])
        self.call["profiles.undo"]({"batch": result["batch"]})
        self.assertEqual(self.files(), before, "one Undo puts every file back")
        self.assertIsNone(self.call["profiles.get"]({"profile_id": profile["id"]})["last_batch"])

    def test_a_switch_that_fails_part_way_puts_back_the_ones_made(self):
        profile = self.capture()
        self.set_items(profile, [{**i, "on": not i["on"]} if i["name"] in ("shared", "p1@m") else i
                                 for i in profile["items"]])
        before = self.files()
        self.claude.fail = True
        with self.assertRaises(ApiError) as caught:
            self.service.profiles.run(FakeJob(), profile["id"])
        self.assertIn("p1@m", str(caught.exception))
        self.assertIn("put back", str(caught.exception))
        self.assertEqual(self.files(), before)

    def test_a_switch_that_cant_be_made_is_shown_and_skipped(self):
        shared = self.fake.proj_a / ".claude" / "settings.json"
        write_json(shared, {switches.SKILLS: {"only-a": "off"}})
        profile = self.capture("A", scope=str(self.fake.proj_a), kinds=["skill"])
        self.set_items(profile, [{**i, "on": True} if i["name"] == "only-a" else i for i in profile["items"]])
        (self.fake.proj_a / ".claude" / switches.LOCAL).write_text("{not json", encoding="utf-8")
        change = self.call["profiles.preview"]({"profile_id": profile["id"]})["changes"]
        self.assertEqual([(c["label"], c["allowed"]) for c in change], [("only-a", False)])
        self.assertIn(switches.LOCAL, change[0]["reason"])
        with self.assertRaises(ApiError, msg="nothing it can change"):
            self.service.profiles.run(FakeJob(), profile["id"])

    def test_editing_renaming_and_deleting(self):
        profile = self.capture(kinds=["plugin"])
        with self.assertRaises(ApiError):
            self.set_items(profile, [{"kind": "hook", "name": "x", "on": True}])
        with self.assertRaises(ApiError):
            self.set_items(profile, [{"kind": "plugin", "name": "p1@m", "on": "yes"}])
        kept = self.set_items(profile, [{"kind": "plugin", "name": "p1@m", "on": False}] * 2)
        self.assertEqual([(i["name"], i["on"], i["change"]) for i in kept["items"]], [("p1@m", False, True)])
        gone = self.set_items(profile, [{"kind": "plugin", "name": "removed@m", "on": True}])
        self.assertIsNone(gone["items"][0]["now"], "a switch that no longer exists is shown, not applied")
        self.assertEqual(self.call["profiles.preview"]({"profile_id": profile["id"]})["missing"], ["removed@m"])
        renamed = self.call["profiles.update"]({"profile_id": profile["id"], "name": "  Quiet   day "})
        self.assertEqual(renamed["name"], "Quiet day")
        self.call["profiles.delete"]({"profile_id": profile["id"]})
        self.assertEqual(self.call["profiles.list"]({})["profiles"], [])
        with self.assertRaises(ApiError):
            self.call["profiles.get"]({"profile_id": profile["id"]})
