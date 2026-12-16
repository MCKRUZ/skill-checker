"""The Permissions page: every allow, ask and deny rule from your settings and your projects', with notes; adding and
removing a rule through the guarded settings writer, and undoing it. A key in a rule never leaves the engine. Reads and
writes a fake home only."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skillcheck.runner import remove_tree
from skillcheck.service.api import Service
from skillcheck.service.protocol import ApiError, Channel

from test_claude_code_sources import FakeHome, write_json
from test_mcp_switch import Sink

TOKEN = "ghp_" + "d" * 36


class PermissionsTest(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-perms-"))
        self.addCleanup(remove_tree, self.tmp)
        self.fake = FakeHome(self.tmp)
        patcher = mock.patch.dict(os.environ, {"USERPROFILE": str(self.fake.home), "HOME": str(self.fake.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.user = self.fake.home / ".claude" / "settings.json"
        settings = json.loads(self.user.read_text(encoding="utf-8"))
        write_json(self.user, {**settings, "permissions": {
            "allow": ["Bash(npm test)", "Bash", "Bash(npm test)"],
            "deny": ["Read(.env)", f"Bash(curl -H 'Authorization: Bearer {TOKEN}' https://x.test)"],
            "defaultMode": "acceptEdits"}})
        self.local = self.fake.proj_a / ".claude" / "settings.local.json"
        write_json(self.local, {"permissions": {"allow": ["Read(.env)", "WebFetch(domain:x.test)"],
                                                "defaultMode": "bypassPermissions"}})
        self.managed = self.tmp / "managed" / "managed-settings.json"
        write_json(self.managed, {"permissions": {"deny": ["WebFetch"]}})
        self.service = Service(Channel(Sink()), home=self.tmp / "app-home", makers=[], claude_home=self.fake.home)
        self.addCleanup(self.service.store.close)
        self.service.permissions.managed_file = self.managed
        self.call = self.service.handlers()

    def listed(self) -> dict:
        return self.call["permissions.list"]({})

    def file(self, path: Path) -> dict:
        return self.call["permissions.get"]({"file": str(path)})

    def rules(self, path: Path, kind: str) -> list:
        return json.loads(path.read_text(encoding="utf-8")).get("permissions", {}).get(kind)

    def test_lists_each_file_with_its_rules_and_notes(self):
        listed = self.listed()
        self.assertEqual([Path(f["file"]) for f in listed["files"]], [self.managed, self.user, self.local],
                         "only files with a permissions section, managed first")
        user = self.file(self.user)
        self.assertEqual(user["scope"], "user")
        self.assertTrue(user["editable"])
        self.assertEqual(user["default_mode"], "acceptEdits")
        allow = user["rules"]["allow"]
        self.assertEqual([r["rule"] for r in allow], ["Bash(npm test)", "Bash", "Bash(npm test)"])
        self.assertEqual([[n["code"] for n in r["notes"]] for r in allow], [[], ["every_command"], ["duplicate"]])
        self.assertFalse(self.file(self.managed)["editable"], "your organization's file is only shown")
        summary = next(f for f in listed["files"] if Path(f["file"]) == self.user)
        self.assertNotIn("rules", summary, "the list carries no full rule lists: they can be thousands long")
        self.assertEqual(summary["counts"], {"allow": 3, "ask": 0, "deny": 2})
        self.assertEqual([(r["list"], r["rule"]) for r in summary["flagged"]],
                         [("allow", "Bash"), ("allow", "Bash(npm test)"), ("deny", summary["flagged"][2]["rule"])])
        with self.assertRaises(ApiError):
            self.call["permissions.get"]({"file": str(self.fake.proj_b / ".claude" / "settings.json")})

    def test_an_allow_that_a_deny_repeats_never_applies(self):
        local = self.file(self.local)
        codes = {r["rule"]: [n["code"] for n in r["notes"]] for r in local["rules"]["allow"]}
        self.assertEqual(codes["Read(.env)"], ["denied_too"], "your own deny wins in every project")
        self.assertEqual(codes["WebFetch(domain:x.test)"], [], "a deny of a different rule isn't the same rule")
        self.assertEqual([n["code"] for n in local["mode_notes"]], ["mode_ignored"],
                         "bypassPermissions doesn't take effect from a project's file")

    def test_a_key_in_a_rule_never_leaves_the_engine(self):
        listed = self.listed()
        self.assertNotIn(TOKEN, json.dumps(listed))
        deny = self.file(self.user)["rules"]["deny"][1]
        self.assertEqual(deny["notes"][0]["code"], "secret_in_rule")
        with self.assertRaises(ApiError):
            self.call["permissions.add"]({"file": str(self.user), "list": "allow", "rule": f"Bash(echo {TOKEN})"})
        removed = self.call["permissions.remove"]({"file": str(self.user), "list": "deny", "index": 1,
                                                   "version": deny["version"]})
        self.assertNotIn(TOKEN, json.dumps(removed))
        self.assertNotIn(TOKEN, json.dumps(self.listed()))
        self.assertNotIn(TOKEN, json.dumps(self.call["permissions.undo"]({"change_id": removed["change_id"]})))
        self.assertEqual(len(self.rules(self.user, "deny")), 2, "undo put the rule back")
        with self.assertRaises(ApiError, msg="the generic undo would hand back the raw settings values"):
            self.call["switch.undo"]({"change_id": removed["change_id"]})

    def test_adding_and_removing_a_rule_and_undoing_it(self):
        added = self.call["permissions.add"]({"file": str(self.local), "list": "deny", "rule": " Bash(rm -rf /) "})
        self.assertEqual(self.rules(self.local, "deny"), ["Bash(rm -rf /)"], "a new list is made, the rule trimmed")
        self.assertEqual(self.listed()["recent"][0]["change_id"], added["change_id"])
        self.call["permissions.undo"]({"change_id": added["change_id"]})
        self.assertIsNone(self.rules(self.local, "deny"), "undo takes the new list away again")
        row = self.file(self.local)["rules"]["allow"][0]
        removed = self.call["permissions.remove"]({"file": str(self.local), "list": "allow", "index": 0,
                                                   "version": row["version"]})
        self.assertEqual(self.rules(self.local, "allow"), ["WebFetch(domain:x.test)"])
        self.assertEqual(self.listed()["recent"][0]["text"], "Removed Read(.env) from allow")
        self.call["permissions.undo"]({"change_id": removed["change_id"]})
        self.assertEqual(self.rules(self.local, "allow"), ["Read(.env)", "WebFetch(domain:x.test)"])

    def test_adding_to_an_empty_list_and_undoing_it_keeps_the_empty_list(self):
        write_json(self.local, {"permissions": {"allow": ["Read(.env)"], "ask": []}})
        added = self.call["permissions.add"]({"file": str(self.local), "list": "ask", "rule": "Bash(git push:*)"})
        self.assertEqual(self.rules(self.local, "ask"), ["Bash(git push:*)"])
        self.call["permissions.undo"]({"change_id": added["change_id"]})
        self.assertEqual(self.rules(self.local, "ask"), [], "undo puts the empty list back, not nothing")
        removed = self.call["permissions.remove"]({"file": str(self.local), "list": "allow", "index": 0,
                                                   "version": self.file(self.local)["rules"]["allow"][0]["version"]})
        self.call["permissions.undo"]({"change_id": removed["change_id"]})
        self.assertEqual(self.rules(self.local, "allow"), ["Read(.env)"])

    def test_refuses_what_it_should_not_change(self):
        with self.assertRaises(ApiError, msg="your organization's file"):
            self.call["permissions.add"]({"file": str(self.managed), "list": "allow", "rule": "Bash(ls)"})
        with self.assertRaises(ApiError, msg="not a rule"):
            self.call["permissions.add"]({"file": str(self.user), "list": "allow", "rule": "*"})
        with self.assertRaises(ApiError, msg="already listed"):
            self.call["permissions.add"]({"file": str(self.user), "list": "allow", "rule": "Bash"})
        with self.assertRaises(ApiError, msg="no such list"):
            self.call["permissions.add"]({"file": str(self.user), "list": "maybe", "rule": "Bash(ls)"})
        stale = self.file(self.user)["rules"]["allow"][0]
        write_json(self.user, {"permissions": {"allow": ["Bash(ls)"]}})
        with self.assertRaises(ApiError, msg="changed outside skillcheck since the page was read"):
            self.call["permissions.remove"]({"file": str(self.user), "list": "allow", "index": 0,
                                             "version": stale["version"]})
        self.assertEqual(self.rules(self.user, "allow"), ["Bash(ls)"])


if __name__ == "__main__":
    unittest.main()
