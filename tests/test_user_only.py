"""User-only: Claude no longer sees a skill, but you can still type it. It is Claude Code's "user-invocable-only" value
of skillOverrides (checked live on Claude Code 2.1.355, 24 Dec 2026), and a state of its own here, neither on nor off."""
import json
from pathlib import Path

from skillcheck import switches
from skillcheck.service.protocol import ApiError
from test_claude_code_sources import write_json
from test_switches import FakeJob, SwitchBase

VALUE = "user-invocable-only"


class UserOnlyTest(SwitchBase):
    def choose(self, row: dict, base: str, except_in: list[Path], rest: str) -> list[dict]:
        return self.sw.skills.set_apply(FakeJob(), row, base, [str(p) for p in except_in], self.rows(), rest)

    def preview(self, row: dict, base: str, except_in: list[Path], rest: str) -> dict:
        return self.sw.skills.set_preview(row, base, [str(p) for p in except_in], self.rows(), rest)

    def local_skills(self, project: Path) -> dict:
        f = self.local(project)
        return json.loads(f.read_text(encoding="utf-8")).get(switches.SKILLS, {}) if f.exists() else {}

    def user_skills(self) -> dict:
        return self.user_settings().get(switches.SKILLS, {})

    def info(self, row: dict) -> dict:
        return self.sw.info(row, self.sw.skills.snapshot())

    def where(self, row: dict) -> tuple:
        w = self.sw.skills.where(row)
        return w["base"], [Path(p).name for p in w["except_in"]], w["rest"]

    def test_user_only_everywhere_writes_claude_codes_value_and_undo_puts_it_back(self) -> None:
        before = self.user_settings()
        row = self.personal("own-a")
        said = self.preview(row, "off", [], "user")
        self.assertTrue(said["allowed"], said["reason"])
        self.assertIn("own-a will be user-only everywhere", said["steps"][0])
        change = self.choose(row, "off", [], "user")[0]
        self.assertEqual(self.user_skills()["own-a"], VALUE)
        self.assertEqual(self.info(row), {"state": "user", "off_in": [], "on_in": [], "user_in": []})
        self.assertEqual(self.where(row), ("off", [], "user"))
        self.sw.log.undo(change["id"])
        self.assertEqual(self.user_settings(), before)

    def test_every_move_between_on_user_only_and_off_lands_where_it_says(self) -> None:
        row = self.personal("own-a")
        choices = {"on": ("on", "off", None), "user": ("off", "user", VALUE), "off": ("off", "off", "off")}
        for first in choices:
            for then in choices:
                if first == then:
                    continue
                with self.subTest(first=first, then=then):
                    for state in (first, then):
                        base, rest, value = choices[state]
                        if self.info(row)["state"] != state:
                            self.choose(row, base, [], rest)
                        self.assertEqual(self.user_skills().get("own-a"), value)
                        self.assertEqual(self.info(row)["state"], state)

    def test_on_in_one_project_and_user_only_elsewhere(self) -> None:
        row = self.personal("own-a")
        self.choose(row, "off", [self.fake.proj_a], "user")
        self.assertEqual((self.user_skills()["own-a"], self.local_skills(self.fake.proj_a)["own-a"]), (VALUE, "on"))
        self.assertEqual((self.info(row)["state"], self.info(row)["on_in"]), ("user", ["proj-a"]))
        self.assertEqual(self.where(row), ("off", ["proj-a"], "user"))

    def test_on_everywhere_but_user_only_in_one_project(self) -> None:
        row = self.personal("own-a")
        self.choose(row, "on", [self.fake.proj_b], "user")
        self.assertNotIn("own-a", self.user_skills())
        self.assertEqual(self.local_skills(self.fake.proj_b), {"own-a": VALUE})
        info = self.info(row)
        self.assertEqual((info["state"], info["user_in"], info["off_in"]), ("some", ["proj-b"], []))
        self.assertEqual(self.where(row), ("on", ["proj-b"], "user"))
        self.choose(row, "on", [self.fake.proj_b], "off")
        self.assertEqual(self.local_skills(self.fake.proj_b), {"own-a": "off"})

    def test_off_in_a_project_inside_a_user_only_skill_is_shown_and_not_guessed_at(self) -> None:
        write_json(self.local(self.fake.proj_a), {switches.SKILLS: {"own-a": "off"}})
        row = self.personal("own-a")
        self.sw.skills.log.write_many(switches.SKILLS, "own-a", [
            {"file": switches.user_file(self.home), "project": None, "value": VALUE, "expect": None}], [], None)
        self.assertEqual((self.info(row)["state"], self.info(row)["off_in"]), ("user", ["proj-a"]))
        self.assertEqual(self.where(row), ("off", [], "mixed"))
        self.choose(row, "off", [], "user")
        self.assertNotIn("own-a", self.local_skills(self.fake.proj_a), "the project follows everywhere again")
        self.assertEqual(self.where(row), ("off", [], "user"))

    def test_a_projects_own_skill_can_be_user_only_there(self) -> None:
        row = self.in_project(self.fake.proj_a, "only-a")
        self.choose(row, "off", [], "user")
        self.assertEqual(self.local_skills(self.fake.proj_a)["only-a"], VALUE)
        self.assertEqual((self.info(row)["state"], self.info(row)["user_in"]), ("user", ["proj-a"]))
        self.assertEqual(self.where(row), ("off", [], "user"))

    def test_name_only_still_counts_as_on_and_is_left_alone(self) -> None:
        data = self.user_settings()
        write_json(switches.user_file(self.home), {**data, switches.SKILLS: {"own-a": "name-only"}})
        row = self.personal("own-a")
        self.assertEqual(self.info(row)["state"], "on")
        self.assertIn("already", self.preview(row, "on", [], "off")["reason"])

    def test_the_request_checks_how_the_rest_is_switched(self) -> None:
        call = self.service.handlers()
        row = self.personal("own-a")
        p = {"skill_id": row["id"], "base": "off", "except_in": []}
        with self.assertRaises(ApiError):
            call["switch.skill.set.preview"]({**p, "rest": "mixed"})
        call["switch.skill.set.apply"]({**p, "rest": "user"})
        self.service.jobs.wait_all()
        self.assertEqual(self.user_skills()["own-a"], VALUE)
        self.assertTrue(call["switch.skill.set.preview"](p)["allowed"], "left out, it means off as before")

    def test_the_skill_list_counts_no_context_for_a_skill_claude_no_longer_sees(self) -> None:
        def listed() -> dict:
            return next(s for s in self.service.handlers()["skills.inventory"]({})["skills"]
                        if s["name"] == "own-a" and s["applies"] == "global")

        row = self.personal("own-a")
        self.assertGreater(listed()["tokens"], 0)
        self.choose(row, "off", [], "user")
        self.assertEqual((listed()["tokens"], listed()["hidden"]), (0, True))
        self.choose(row, "off", [self.fake.proj_a], "user")
        self.assertGreater(listed()["tokens"], 0, "still read by Claude in the project where it is on")


class UserOnlyProfileTest(SwitchBase):
    def test_a_profile_remembers_user_only_and_puts_it_back(self) -> None:
        call = self.service.handlers()
        row = self.personal("own-a")
        self.sw.skills.set_apply(FakeJob(), row, "off", [], self.rows(), "user")
        saved = call["profiles.capture"]({"name": "Quiet", "scope": "everywhere", "kinds": ["skill"]})
        mine = next(i for i in saved["items"] if i["name"] == "own-a")
        self.assertEqual((mine["on"], mine["user_only"], mine["now"], mine["change"]), (False, True, "user", False))
        self.sw.skills.set_apply(FakeJob(), row, "on", [], self.rows())
        change = call["profiles.preview"]({"profile_id": saved["id"]})["changes"]
        self.assertEqual([(c["name"], c["user_only"]) for c in change], [("own-a", True)])
        self.service.profiles.run(FakeJob(), saved["id"])
        self.assertEqual(self.user_settings()[switches.SKILLS]["own-a"], VALUE)

    def test_user_only_is_refused_for_a_plugin_or_a_server_and_together_with_on(self) -> None:
        call = self.service.handlers()
        saved = call["profiles.capture"]({"name": "Now", "scope": "everywhere", "kinds": ["skill", "plugin"]})
        for bad in ({"kind": "plugin", "name": "p1@m", "on": False, "user_only": True},
                    {"kind": "skill", "name": "own-a", "on": True, "user_only": True},
                    {"kind": "skill", "name": "own-a", "on": False, "user_only": "yes"}):
            with self.subTest(bad=bad), self.assertRaises(ApiError):
                call["profiles.update"]({"profile_id": saved["id"], "items": [bad]})
