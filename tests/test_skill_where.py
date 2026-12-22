"""Choosing where a skill is on: on or off everywhere, except in the projects picked. Claude Code lets a project's
local "on" beat an "off" from a wider settings file (checked live on Claude Code 2.1.329, 22 Dec 2026), so a skill
that is off everywhere can still run in the projects chosen. Every write of one choice is undone together."""
import json
from pathlib import Path
from unittest import mock

from skillcheck import claude_code, switches
from skillcheck.service.protocol import ApiError
from test_claude_code_sources import write_json
from test_switches import FakeJob, SwitchBase


class WhereTest(SwitchBase):
    def preview(self, row: dict, base: str, except_in: list[Path]) -> dict:
        return self.sw.skills.set_preview(row, base, [str(p) for p in except_in], self.rows())

    def choose(self, row: dict, base: str, except_in: list[Path]) -> list[dict]:
        return self.sw.skills.set_apply(FakeJob(), row, base, [str(p) for p in except_in], self.rows())

    def local_skills(self, project: Path) -> dict:
        f = self.local(project)
        return json.loads(f.read_text(encoding="utf-8")).get(switches.SKILLS, {}) if f.exists() else {}

    def user_skills(self) -> dict:
        return self.user_settings().get(switches.SKILLS, {})

    def info(self, row: dict) -> dict:
        return self.sw.info(row, self.sw.skills.snapshot())

    def test_off_everywhere_but_on_in_two_projects_writes_each_and_undoes_as_one(self) -> None:
        before = switches.user_file(self.home).read_text(encoding="utf-8")
        row = self.personal("own-a")
        preview = self.preview(row, "off", [self.fake.proj_a, self.fake.proj_b])
        self.assertTrue(preview["allowed"], preview["reason"])
        changes = self.choose(row, "off", [self.fake.proj_a, self.fake.proj_b])
        self.assertEqual(self.user_skills()["own-a"], "off")
        self.assertEqual(self.local_skills(self.fake.proj_a)["own-a"], "on")
        self.assertEqual(self.local_skills(self.fake.proj_b)["own-a"], "on")
        info = self.info(row)
        self.assertEqual((info["state"], sorted(info["on_in"])), ("off", ["proj-a", "proj-b"]))
        self.assertEqual(len(changes), 3)
        self.assertEqual(len({c["batch"] for c in changes}), 1, "one choice is one change to undo")
        self.sw.log.undo(changes[-1]["id"])
        self.assertEqual(json.loads(switches.user_file(self.home).read_text(encoding="utf-8")), json.loads(before))
        self.assertNotIn("own-a", self.local_skills(self.fake.proj_a))
        self.assertNotIn("own-a", self.local_skills(self.fake.proj_b))

    def test_turning_on_in_one_project_while_off_everywhere_is_allowed(self) -> None:
        row = self.personal("own-a")
        self.switch(row, "off", "everywhere")
        preview = self.sw.skills.preview(row, "on", str(self.fake.proj_b), self.rows())
        self.assertTrue(preview["allowed"], preview["reason"])
        self.switch(row, "on", self.fake.proj_b)
        self.assertEqual(self.local_skills(self.fake.proj_b), {"own-a": "on"})
        self.assertEqual(self.info(row)["on_in"], ["proj-b"])

    def test_off_in_a_project_removes_its_own_on_rather_than_stacking_an_off(self) -> None:
        row = self.personal("own-a")
        self.switch(row, "off", "everywhere")
        self.switch(row, "on", self.fake.proj_a)
        self.switch(row, "off", self.fake.proj_a)
        self.assertNotIn("own-a", self.local_skills(self.fake.proj_a))

    def test_back_to_on_everywhere_clears_the_project_exceptions(self) -> None:
        row = self.personal("own-a")
        self.choose(row, "off", [self.fake.proj_a, self.fake.proj_b])
        self.choose(row, "on", [])
        self.assertNotIn("own-a", self.user_skills())
        self.assertNotIn("own-a", self.local_skills(self.fake.proj_a))
        self.assertNotIn("own-a", self.local_skills(self.fake.proj_b))
        self.assertEqual(self.info(row)["state"], "on")

    def test_on_everywhere_except_one_project_switches_it_off_there_only(self) -> None:
        row = self.personal("own-a")
        self.choose(row, "on", [self.fake.proj_b])
        self.assertNotIn("own-a", self.user_skills())
        self.assertEqual(self.local_skills(self.fake.proj_b), {"own-a": "off"})
        self.assertEqual(self.info(row)["off_in"], ["proj-b"])

    def test_off_everywhere_says_where_a_project_keeps_it_on(self) -> None:
        write_json(self.local(self.fake.proj_a), {switches.SKILLS: {"own-a": "on"}})
        preview = self.sw.skills.preview(self.personal("own-a"), "off", "everywhere", self.rows())
        self.assertTrue(any("proj-a" in n and "stays on" in n for n in preview["notes"]), preview["notes"])

    def test_the_current_choice_comes_back_with_the_projects_sorted_and_their_folder(self) -> None:
        extra = [self.tmp / "repos" / "Zeta", self.tmp / "other" / "alpha"]
        for p in extra:
            p.mkdir(parents=True)
        listed = json.loads((self.home / ".claude.json").read_text(encoding="utf-8"))
        listed["projects"].update({p.as_posix(): {} for p in extra})
        write_json(self.home / ".claude.json", listed)
        row = self.personal("own-a")
        self.choose(row, "off", [self.fake.proj_b])
        where = self.sw.skills.where(row)
        names = [p["name"] for p in where["projects"]]
        self.assertEqual(names, ["alpha", "proj-a", "proj-b", "Zeta"])
        self.assertEqual({p["name"]: Path(p["parent"]).name for p in where["projects"]}["alpha"], "other")
        b = next(p["path"] for p in where["projects"] if p["name"] == "proj-b")
        self.assertEqual((where["base"], where["except_in"]), ("off", [b]))

    def test_a_project_skill_is_chosen_in_its_own_project_only(self) -> None:
        row = self.in_project(self.fake.proj_a, "only-a")
        user_before = self.user_skills()
        self.choose(row, "off", [])
        self.assertEqual(self.local_skills(self.fake.proj_a)["only-a"], "off")
        self.assertEqual(self.user_skills(), user_before)
        self.assertEqual(self.sw.skills.where(row)["base"], "off")
        refused = self.preview(row, "off", [self.fake.proj_b])
        self.assertFalse(refused["allowed"])
        self.assertIn("proj-a", refused["reason"])

    def test_a_choice_that_changes_nothing_is_refused(self) -> None:
        preview = self.preview(self.personal("own-a"), "on", [])
        self.assertFalse(preview["allowed"])
        self.assertIn("already", preview["reason"])

    def test_a_project_claude_code_has_not_opened_is_refused(self) -> None:
        preview = self.preview(self.personal("own-a"), "off", [self.tmp / "nowhere"])
        self.assertFalse(preview["allowed"])

    def test_a_failed_write_puts_back_what_was_already_written(self) -> None:
        row = self.personal("own-a")
        real_write, calls = switches.write, [0]

        def flaky(*args, **kwargs):
            calls[0] += 1
            if calls[0] == 2:
                raise switches.SettingsError("the disk said no")
            return real_write(*args, **kwargs)

        with mock.patch.object(switches, "write", flaky), self.assertRaises(ApiError):
            self.choose(row, "off", [self.fake.proj_a, self.fake.proj_b])
        self.assertNotIn("own-a", self.user_skills())
        self.assertNotIn("own-a", self.local_skills(self.fake.proj_a))
        self.assertNotIn("own-a", self.local_skills(self.fake.proj_b))

    def test_save_and_undo_through_the_engine_write_and_put_back_every_file(self) -> None:
        call = self.service.handlers()
        row = self.personal("own-a")
        self.assertEqual(call["switch.skill.where"]({"skill_id": row["id"]})["base"], "on")
        p = {"skill_id": row["id"], "base": "off", "except_in": [str(self.fake.proj_a), str(self.fake.proj_b)]}
        self.assertTrue(call["switch.skill.set.preview"](p)["allowed"])
        for bad in ({**p, "base": "maybe"}, {**p, "except_in": "not-a-list"}, {**p, "except_in": [""]}):
            with self.assertRaises(ApiError):
                call["switch.skill.set.preview"](bad)
        call["switch.skill.set.apply"](p)
        self.service.jobs.wait_all()
        self.assertEqual(self.user_skills()["own-a"], "off")
        self.assertEqual(self.local_skills(self.fake.proj_a)["own-a"], "on")
        self.assertEqual(self.local_skills(self.fake.proj_b)["own-a"], "on")
        changes = self.sw.changes(row)
        self.assertEqual(len(changes), 3)
        self.assertEqual(len({c["batch"] for c in changes}), 1)
        call["switch.undo"]({"change_id": changes[0]["id"]})
        self.service.jobs.wait_all()
        self.assertNotIn("own-a", self.user_skills())
        self.assertNotIn("own-a", self.local_skills(self.fake.proj_a))
        self.assertNotIn("own-a", self.local_skills(self.fake.proj_b))
        self.assertTrue(all(c["undone_at"] for c in self.sw.changes(row)))


class FolderGroupTest(SwitchBase):
    """Folders Claude Code was opened in that aren't projects (a drive, a system or app folder, Downloads, a temp
    folder, ~/.claude, a folder that only holds projects) are listed after the projects, so they stay reachable."""

    def open_in(self, *folders: Path) -> None:
        for p in folders:
            p.mkdir(parents=True, exist_ok=True)
        listed = json.loads((self.home / ".claude.json").read_text(encoding="utf-8"))
        listed["projects"].update({p.as_posix(): {} for p in folders})
        write_json(self.home / ".claude.json", listed)

    def test_other_folders_come_after_the_projects_each_sorted_by_name(self) -> None:
        repos, mono = self.tmp / "repos", self.tmp / "mono"
        others = [self.home / "Downloads", self.home / "Downloads" / "Walk", self.home / "OneDrive" / "Documents",
                  self.home / "AppData" / "Roaming" / "scratch", self.home / ".claude", self.tmp / "tmp", repos]
        projects = [repos / "Zeta", self.tmp / "other" / "alpha", mono, mono / "pkg", self.home / "Code" / "beta"]
        (self.home / "Code").mkdir(parents=True)
        self.open_in(*others, *projects)
        mono.joinpath("CLAUDE.md").write_text("# mono", encoding="utf-8")   # holds a project, but is one itself
        choices = claude_code.project_choices(self.home)
        group = {claude_code.project_key(Path(c["path"])): c["group"] for c in choices}
        self.assertEqual({k for k, g in group.items() if g == "other"},
                         {claude_code.project_key(p) for p in others})
        self.assertEqual(group[claude_code.project_key(self.fake.proj_a)], "project")
        kinds = [c["group"] for c in choices]
        self.assertEqual(kinds, sorted(kinds, key=lambda g: g != "project"), "projects first, then the rest")
        for g in ("project", "other"):
            names = [c["name"].lower() for c in choices if c["group"] == g]
            self.assertEqual(names, sorted(names))

    def test_a_drive_and_the_system_folders_are_not_projects(self) -> None:
        for p in (Path("D:/"), Path("C:/Windows"), Path("C:/Program Files/Games/x"), Path("C:/ProgramData/y")):
            self.assertEqual(claude_code.folder_group(p, [], self.home), "other", p)
        self.assertEqual(claude_code.folder_group(Path("C:/Work/thing"), [], self.home), "project")
