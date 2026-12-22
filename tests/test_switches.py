"""Switching skills and plugins on and off with Claude Code's own settings: one entry changes and nothing else,
the most specific settings file wins, undo puts back exactly what was there, plugin switches go through Claude
Code's command, and usage follows the switches over time. Everything runs in a fake home, never the real one."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skillcheck import claude_code, runner, switches
from skillcheck.runner import remove_tree
from skillcheck.service.api import Service
from skillcheck.service.protocol import ApiError, Channel
from skillcheck.service.switch_log import ALWAYS
from test_claude_code_sources import FakeHome, skill, write_json


class Sink:
    def write(self, text: str) -> None:
        pass

    def flush(self) -> None:
        pass


class FakeJob:
    def step(self, text: str, **_extra) -> None:
        pass

    def emit(self, *_a, **_k) -> None:
        pass

    def cancelled(self) -> bool:
        return False


class FakeClaude:
    """Stands in for `claude plugin enable|disable <id> --scope user|local --json`, writing what Claude Code
    writes: the plugin's entry in the user's or the project's local settings file."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.calls: list[tuple[list[str], Path]] = []
        self.fail = False

    def __call__(self, args: list[str], cwd: Path) -> tuple[int, dict]:
        self.calls.append((args, cwd))
        if self.fail:
            return 1, {"outcome": "error", "message": "the stand-in was told to fail"}
        verb, plugin_id, scope = args[1], args[2], args[args.index("--scope") + 1]
        file = switches.user_file(self.home) if scope == "user" else cwd / ".claude" / switches.LOCAL
        data = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
        data.setdefault(switches.PLUGINS, {})[plugin_id] = verb == "enable"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(data), encoding="utf-8")
        return 0, {"outcome": "ok"}


class SwitchBase(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-switch-"))
        self.addCleanup(remove_tree, self.tmp)
        self.fake = FakeHome(self.tmp)
        self.home = self.fake.home
        skill(self.fake.proj_a / ".claude" / "skills" / "own-a")           # the same name in a project
        patcher = mock.patch.dict(os.environ, {"USERPROFILE": str(self.home), "HOME": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.claude = FakeClaude(self.home)
        self.service = Service(Channel(Sink()), home=self.tmp / "app-home", makers=[], claude_home=self.home,
                               plugin_cli=self.claude)
        self.addCleanup(self.service.store.close)
        self.sw = self.service.switches
        self.service.workspace.import_source(claude_code.SOURCE)

    def rows(self) -> list[dict]:
        return self.service.store.all("SELECT * FROM skills")

    def personal(self, name: str) -> dict:
        return self.service.store.one("SELECT * FROM skills WHERE origin_ref = ?",
                                      f"{self.home / '.claude' / 'skills'}#{name}")

    def in_project(self, project: Path, name: str) -> dict:
        return self.service.store.one("SELECT * FROM skills WHERE origin_ref = ?",
                                      f"project:{claude_code.project_key(project)}#{name}")

    def user_settings(self) -> dict:
        return json.loads(switches.user_file(self.home).read_text(encoding="utf-8"))

    def local(self, project: Path) -> Path:
        return project / ".claude" / switches.LOCAL

    def switch(self, row: dict, turn: str, scope) -> dict:
        return self.sw.skills.apply(FakeJob(), row, turn, str(scope), self.rows())


class SettingsFileTest(SwitchBase):
    def test_a_write_changes_one_entry_keeps_the_rest_and_a_copy(self) -> None:
        before = self.user_settings()
        switches.write(switches.user_file(self.home), switches.SKILLS, "own-a", "off", None, self.tmp / "bak")
        after = self.user_settings()
        self.assertEqual(after[switches.SKILLS], {"own-a": "off"})
        self.assertEqual({k: v for k, v in after.items() if k != switches.SKILLS}, before)
        self.assertEqual(len(list((self.tmp / "bak").iterdir())), 1)
        switches.write(switches.user_file(self.home), switches.SKILLS, "own-a", None, "off", self.tmp / "bak2")
        self.assertEqual(self.user_settings(), before, "removing the last entry removes the section too")

    def test_a_file_changed_meanwhile_or_not_json_is_never_written(self) -> None:
        f = switches.user_file(self.home)
        with self.assertRaises(switches.SettingsError):
            switches.write(f, switches.SKILLS, "own-a", "off", "on", self.tmp / "bak")
        bad = self.fake.proj_b / ".claude" / switches.LOCAL
        bad.write_text("{not json", encoding="utf-8")
        with self.assertRaises(switches.SettingsError):
            switches.write(bad, switches.SKILLS, "b1", "off", None, self.tmp / "bak")
        self.assertEqual(bad.read_text(encoding="utf-8"), "{not json")

    def test_the_most_specific_file_wins_for_each_entry(self) -> None:
        write_json(switches.user_file(self.home), {switches.SKILLS: {"x": "off", "y": "off"}})
        write_json(self.fake.proj_a / ".claude" / switches.SHARED, {switches.SKILLS: {"y": "on", "z": "off"}})
        write_json(self.local(self.fake.proj_a), {switches.SKILLS: {"z": "on"}})
        snap = switches.Snapshot(self.home, [self.fake.proj_a])
        self.assertEqual(snap.effective(self.fake.proj_a, switches.SKILLS, "x"), "off")
        self.assertEqual(snap.effective(self.fake.proj_a, switches.SKILLS, "y"), "on")
        self.assertEqual(snap.effective(self.fake.proj_a, switches.SKILLS, "z"), "on")
        self.assertEqual(snap.effective(None, switches.SKILLS, "y"), "off")


class ByteOrderMarkTest(SwitchBase):
    """Windows editors save JSON with a UTF-8 byte-order mark (one of Matt's projects has one); every reader of a
    settings file must accept it."""

    def test_a_settings_file_starting_with_a_byte_order_mark_is_read_and_written(self) -> None:
        f = self.local(self.fake.proj_a)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({switches.SKILLS: {"only-a": "off"}, switches.PLUGINS: {"p1@m": False}}),
                     encoding="utf-8-sig")
        snap = self.sw.snapshot()
        self.assertEqual(snap.effective(self.fake.proj_a, switches.SKILLS, "only-a"), "off")
        listed = {p["id"]: p for p in self.sw.plugins.list(self.rows())}
        self.assertEqual(listed["p1@m"]["differs_in"], ["proj-a"])
        names = {fd.ref for fd in claude_code.find_skills(self.home)}
        self.assertFalse(any("#d1" in r and "proj-a" in r for r in names), "p1 isn't loaded in proj-a")
        self.switch(self.personal("own-a"), "off", self.fake.proj_a)
        self.assertEqual(switches.read(f)[switches.SKILLS], {"only-a": "off", "own-a": "off"})


class SkillSwitchTest(SwitchBase):
    def test_off_everywhere_names_every_copy_and_undo_restores_the_file_exactly(self) -> None:
        before = switches.user_file(self.home).read_text(encoding="utf-8")
        row = self.personal("own-a")
        preview = self.sw.skills.preview(row, "off", "everywhere", self.rows())
        self.assertTrue(preview["allowed"], preview["reason"])
        self.assertIn("proj-a", " ".join(preview["steps"]), "the project copy with that name goes off too")
        change = self.switch(row, "off", "everywhere")
        self.assertEqual(self.user_settings()[switches.SKILLS]["own-a"], "off")
        listed = {s["id"]: s for s in self.service.handlers()["skills.list"]({})}
        self.assertEqual(listed[row["id"]]["switch"]["state"], "off")
        self.assertEqual(listed[self.in_project(self.fake.proj_a, "own-a")["id"]]["switch"]["state"], "off")
        self.sw.log.undo(change["id"])
        self.assertEqual(json.loads(switches.user_file(self.home).read_text(encoding="utf-8")), json.loads(before))

    def test_off_in_one_project_uses_its_local_file_and_keeps_it_out_of_git(self) -> None:
        subprocess.run(["git", "init", "-q", str(self.fake.proj_b)], check=True, creationflags=runner.NO_WINDOW)
        row = self.personal("own-a")
        preview = self.sw.skills.preview(row, "off", str(self.fake.proj_b), self.rows())
        self.assertTrue(any("git" in n for n in preview["notes"]))
        self.switch(row, "off", self.fake.proj_b)
        self.assertEqual(json.loads(self.local(self.fake.proj_b).read_text(encoding="utf-8")),
                         {switches.SKILLS: {"own-a": "off"}})
        ignored = subprocess.run(["git", "-C", str(self.fake.proj_b), "check-ignore", "-q",
                                  ".claude/settings.local.json"], creationflags=runner.NO_WINDOW)
        self.assertEqual(ignored.returncode, 0)
        status = subprocess.run(["git", "-C", str(self.fake.proj_b), "status", "--porcelain", "--", ".gitignore"],
                                capture_output=True, text=True, creationflags=runner.NO_WINDOW)
        self.assertEqual(status.stdout, "", "no tracked file changes")
        info = self.sw.info(row, self.sw.skills.snapshot())
        self.assertEqual((info["state"], info["off_in"]), ("some", ["proj-b"]))

    def test_plugin_claude_ai_and_wrong_place_switches_are_refused_with_the_reason(self) -> None:
        def reason(row: dict, scope: str) -> str:
            preview = self.sw.skills.preview(row, "off", scope, self.rows())
            self.assertFalse(preview["allowed"])
            with self.assertRaises(ApiError):
                self.sw.skills.apply(FakeJob(), row, "off", scope, self.rows())
            return preview["reason"]

        by_via = {r["origin"].get("via"): r for r in self.rows()}
        self.assertIn("Plugins page", reason(by_via["plugin"], "everywhere"))
        self.assertIn("Claude.ai", reason(by_via["claude_ai"], "everywhere"))
        self.assertIn("proj-a", reason(self.in_project(self.fake.proj_a, "only-a"), "everywhere"))
        self.switch(self.personal("own-a"), "off", "everywhere")
        self.assertIn("already off", reason(self.personal("own-a"), "everywhere"))

    def test_a_switch_set_in_a_committed_file_is_beaten_locally_and_left_alone(self) -> None:
        shared = self.fake.proj_b / ".claude" / switches.SHARED
        write_json(shared, {switches.SKILLS: {"b1": "off"}})
        committed = shared.read_text(encoding="utf-8")
        row = self.in_project(self.fake.proj_b, "b1")
        preview = self.sw.skills.preview(row, "on", str(self.fake.proj_b), self.rows())
        self.assertTrue(preview["allowed"], preview["reason"])
        self.switch(row, "on", self.fake.proj_b)
        self.assertEqual(json.loads(self.local(self.fake.proj_b).read_text(encoding="utf-8")),
                         {switches.SKILLS: {"b1": "on"}})
        self.assertEqual(shared.read_text(encoding="utf-8"), committed, "the committed file is never written")
        self.assertEqual(self.sw.info(row, self.sw.skills.snapshot())["state"], "on")

    def test_undo_refuses_when_the_setting_was_changed_by_hand(self) -> None:
        change = self.switch(self.personal("own-a"), "off", "everywhere")
        data = self.user_settings()
        data[switches.SKILLS]["own-a"] = "name-only"
        write_json(switches.user_file(self.home), data)
        with self.assertRaises(ApiError):
            self.sw.log.undo(change["id"])
        self.assertEqual(self.user_settings()[switches.SKILLS]["own-a"], "name-only")

    def test_switches_set_elsewhere_are_logged_when_seen(self) -> None:
        self.sw.snapshot()
        data = self.user_settings()
        data[switches.SKILLS] = {"own-a": "off"}
        write_json(switches.user_file(self.home), data)
        self.sw.snapshot()
        seen = self.service.store.all("SELECT * FROM switch_changes WHERE section = ? AND source = 'seen'",
                                      switches.SKILLS)
        self.assertEqual([(c["name"], c["after"]) for c in seen], [("own-a", "off")])
        self.assertNotEqual(seen[0]["at"], ALWAYS, "a change after the first look is dated when it was seen")


class SameNameTest(SwitchBase):
    def test_a_global_copy_hides_the_project_copy_and_a_switch_by_name_covers_both(self) -> None:
        row = self.personal("own-a")
        project_copy = self.in_project(self.fake.proj_a, "own-a")
        roles = {c["id"]: c["role"] for c in self.sw.same_name(row, self.rows(), self.sw.snapshot())}
        self.assertEqual(roles[project_copy["id"]], "project_shadowed")
        self.switch(row, "off", self.fake.proj_a)
        roles = {c["id"]: c["role"] for c in self.sw.same_name(row, self.rows(), self.sw.snapshot())}
        self.assertEqual(roles[project_copy["id"]], "off", "the switch goes by name, so it covers this copy too")

    def test_once_the_global_copy_is_set_aside_the_project_copy_runs(self) -> None:
        row = self.personal("own-a")
        project_copy = self.in_project(self.fake.proj_a, "own-a")
        self.service.reorg.apply(FakeJob(), row["id"], "aside", None, "copy")
        roles = {c["id"]: c["role"] for c in self.sw.same_name(project_copy, self.rows(), self.sw.snapshot())}
        self.assertEqual(roles[row["id"]], "aside")
        self.assertNotIn("project_shadowed", roles.values())


class ReturnedAsideTest(SwitchBase):
    """A pack skill set aside whose link the installer put back is loaded again, so everything that asks whether a
    global copy runs (same-name roles, its switch, the copies a switch covers) must treat it as running."""

    def test_a_set_aside_copy_back_in_the_skills_folder_counts_as_running(self) -> None:
        skill(self.fake.proj_a / ".claude" / "skills" / "packed")
        self.service.workspace.import_source(claude_code.SOURCE)
        row, project_copy = self.personal("packed"), self.in_project(self.fake.proj_a, "packed")
        self.service.reorg.apply(FakeJob(), row["id"], "aside", None, "copy")
        os.symlink(self.home / ".agents" / "skills" / "packed", self.home / ".claude" / "skills" / "packed",
                   target_is_directory=True)
        self.service.workspace.import_source(claude_code.SOURCE)
        row = self.personal("packed")
        self.assertEqual(row["origin"]["applies"], "aside")
        snap = self.sw.snapshot()

        roles = {c["id"]: c["role"] for c in self.sw.same_name(project_copy, self.rows(), snap)}
        self.assertEqual(roles[row["id"]], "global")
        roles = {c["id"]: c["role"] for c in self.sw.same_name(row, self.rows(), snap)}
        self.assertEqual(roles[project_copy["id"]], "project_shadowed")
        self.assertIsNotNone(self.sw.info(row, snap), "the copy that runs can be switched off")
        steps = " ".join(self.sw.skills.preview(project_copy, "off", str(self.fake.proj_a), self.rows())["steps"])
        self.assertIn("your global copy", steps)


class PluginSwitchTest(SwitchBase):
    def test_off_everywhere_goes_through_claude_code_and_undo_restores_the_entry(self) -> None:
        change = self.sw.plugins.apply(FakeJob(), "p1@m", "off", "everywhere")
        self.assertEqual(self.claude.calls[0], (["plugin", "disable", "p1@m", "--scope", "user", "--json"], self.home))
        self.assertIs(self.user_settings()[switches.PLUGINS]["p1@m"], False)
        listed = {p["id"]: p for p in self.sw.plugins.list(self.rows())}
        self.assertFalse(listed["p1@m"]["on"])
        self.sw.log.undo(change["id"])
        self.assertIs(self.user_settings()[switches.PLUGINS]["p1@m"], True)

    def test_a_plugin_lists_its_skills_by_the_names_on_the_board(self) -> None:
        listed = {p["id"]: p for p in self.sw.plugins.list(self.rows())}
        self.assertEqual(listed["p3@m"]["skill_names"], ["p3"], "a SKILL.md at the plugin's root, not its folder")
        self.assertEqual(sorted(listed["p1@m"]["skill_names"]), ["d1", "e1"])

    def test_each_plugin_says_where_it_is_installed(self) -> None:
        path = self.home / ".claude" / "plugins" / "installed_plugins.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["plugins"]["mine@m"] = [{"scope": "local", "projectPath": str(self.fake.proj_a),
                                      "installPath": str(self.fake.plugins / "p3" / "1.0"), "version": "1.0"}]
        path.write_text(json.dumps(data), encoding="utf-8")
        listed = {p["id"]: p for p in self.sw.plugins.list(self.rows())}
        self.assertEqual(listed["p1@m"]["scope"], "user", "every project on this computer")
        self.assertEqual(listed["projplug@m"]["scope"], "project", "one project, in its shared settings")
        self.assertEqual(listed["mine@m"]["scope"], "local", "one project, on this computer only")
        self.assertEqual(listed["mine@m"]["project"], str(self.fake.proj_a.resolve()))
        self.assertEqual(listed["design@synced"]["scope"], "account", "synced from the Claude.ai account")

    def test_off_in_one_project_only_and_undo_removes_the_entry_it_added(self) -> None:
        change = self.sw.plugins.apply(FakeJob(), "p1@m", "off", str(self.fake.proj_a))
        self.assertEqual(self.claude.calls[0][1], self.fake.proj_a.resolve())
        listed = {p["id"]: p for p in self.sw.plugins.list(self.rows())}
        self.assertTrue(listed["p1@m"]["on"])
        self.assertEqual(listed["p1@m"]["differs_in"], ["proj-a"])
        self.sw.log.undo(change["id"])
        self.assertNotIn("p1@m", json.loads(self.local(self.fake.proj_a).read_text(encoding="utf-8")).get(
            switches.PLUGINS, {}))

    def test_synced_plugins_carry_the_desktop_warning_and_bad_requests_are_refused(self) -> None:
        preview = self.sw.plugins.preview("design@synced", "off", "everywhere")
        self.assertTrue(preview["allowed"], preview["reason"])
        self.assertTrue(any("desktop app" in n for n in preview["notes"]))
        self.assertIn("already off", self.sw.plugins.preview("off@m", "off", "everywhere")["reason"])
        self.assertIn("proj-b", self.sw.plugins.preview("projplug@m", "off", "everywhere")["reason"])
        self.assertIn("No installed plugin", self.sw.plugins.preview("nope@m", "off", "everywhere")["reason"])
        self.assertEqual(self.claude.calls, [], "a preview runs nothing")

    def test_a_failed_command_records_no_change(self) -> None:
        self.service.switches.plugins.cli = lambda args, cwd: (1, {"message": "Plugin is required by your org"})
        with self.assertRaises(ApiError) as e:
            self.sw.plugins.apply(FakeJob(), "p1@m", "off", "everywhere")
        self.assertIn("required", str(e.exception))
        self.assertEqual(self.service.store.all("SELECT * FROM switch_changes WHERE source = 'skillcheck'"), [])


class UsageFollowsSwitchesTest(SwitchBase):
    def test_runs_while_a_name_is_off_in_a_project_are_credited_to_no_copy_there(self) -> None:
        row = self.personal("own-a")
        project_copy = self.in_project(self.fake.proj_a, "own-a")
        change = self.switch(row, "off", self.fake.proj_a)
        self.service.store.update("switch_changes", change["id"], {"at": "2030-01-01T00:00:00Z"})
        logs = self.home / ".claude" / "projects" / "p"
        logs.mkdir(parents=True)
        lines = [json.dumps({"type": "assistant", "timestamp": at, "cwd": str(cwd), "uuid": at + str(cwd),
                             "message": {"content": [{"type": "tool_use", "id": at + str(cwd), "name": "Skill",
                                                      "input": {"skill": "own-a"}}]}})
                 for at, cwd in (("2020-01-01T00:00:00Z", self.fake.proj_a), ("2035-01-01T00:00:00Z", self.fake.proj_a),
                                 ("2035-01-01T00:00:00Z", self.fake.proj_b))]
        (logs / "s.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.service.usage.scan(FakeJob())
        stats = self.service.usage.by_skill(self.rows())
        self.assertEqual(stats[row["id"]]["uses"], 2, "before the switch, and in another project")
        self.assertNotIn(project_copy["id"], stats, "the switch covered proj-a's copy too, so no copy is credited")


if __name__ == "__main__":
    unittest.main()


class SameSecondUndoTest(unittest.TestCase):
    """The log's times are whole seconds, so two changes to one entry often share a time; which came later is
    the order they were written in."""

    def test_undo_knows_which_of_two_same_second_changes_came_later(self) -> None:
        from skillcheck.service.store import Store
        from skillcheck.service.switch_log import SwitchLog
        tmp = Path(tempfile.mkdtemp(prefix="skillcheck-samesec-"))
        self.addCleanup(remove_tree, tmp)
        store = Store(tmp / "app.db")
        self.addCleanup(store.close)
        log = SwitchLog(store, tmp / "backups")
        file = tmp / "settings.json"
        with mock.patch("skillcheck.service.switch_log.utc_now", return_value="2026-12-16T10:00:00Z"):
            first = log.write("skillOverrides", "a", file, None, "off", None, [])
            second = log.write("skillOverrides", "a", file, None, "on", "off", [])
        with self.assertRaises(ApiError, msg="the first can't be undone while the second stands"):
            log.undo(first["id"])
        log.undo(second["id"])
        log.undo(first["id"])
        self.assertEqual(switches.read(file), {})


class BatchUndoTest(unittest.TestCase):
    """A batch can hold several switches in one settings file (a profile turning two skills off); Undo puts every
    one of them back, not only the first."""

    def test_undo_puts_back_every_switch_of_a_batch_in_one_file(self) -> None:
        from skillcheck.service.store import Store
        from skillcheck.service.switch_log import SwitchLog
        tmp = Path(tempfile.mkdtemp(prefix="skillcheck-batch-"))
        self.addCleanup(remove_tree, tmp)
        store = Store(tmp / "app.db")
        self.addCleanup(store.close)
        log = SwitchLog(store, tmp / "backups")
        file = tmp / "settings.json"
        write_json(file, {"enabledPlugins": {"p@m": True}})
        log.write("skillOverrides", "a", file, None, "off", None, [], batch="batch_1")
        log.write("skillOverrides", "b", file, None, "off", None, [], batch="batch_1")
        last = log.record("enabledPlugins", "p@m", file, None, True, False, [], batch="batch_1")
        switches.write(file, "enabledPlugins", "p@m", False, True, tmp / "bak")
        log.undo(last["id"])
        self.assertEqual(switches.read(file), {"enabledPlugins": {"p@m": True}})
        self.assertEqual(store.one("SELECT COUNT(*) AS n FROM switch_changes WHERE undone_at IS NULL")["n"], 0)
