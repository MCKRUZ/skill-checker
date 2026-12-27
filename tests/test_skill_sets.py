"""Choosing where a whole set of skills is on in one go. A suite is a skill whose folder holds other skills (a course
toolkit whose repo carries its own skills); a pack is the skills one installer brought from one repo; a plugin is a
Claude Code plugin. A suite's or pack's skills follow the set only while each is set the same way as the set, so a
skill set by hand keeps its own setting; a plugin's skills always move with it, since Claude Code switches them only
through the plugin. Every write of one choice is undone together. Everything runs in a fake home."""
import json
from pathlib import Path

from skillcheck import claude_code, switches
from skillcheck.service.protocol import ApiError
from test_claude_code_sources import link, skill, write_json
from test_switches import FakeJob, SwitchBase


class SetBase(SwitchBase):
    def setUp(self) -> None:
        super().setUp()
        personal = self.home / ".claude" / "skills"
        kit = self.tmp / "repos" / "toolkit"
        skill(kit, "toolkit")
        for name in ("t1", "t2", "t3"):
            skill(kit / ".claude" / "skills" / name)
            link(personal / name, kit / ".claude" / "skills" / name)
        link(personal / "toolkit", kit)
        packs = self.home / ".agents" / "skills"
        lock = json.loads((self.home / ".agents" / ".skill-lock.json").read_text(encoding="utf-8"))
        for name in ("pk1", "pk2", "pk3"):
            skill(packs / name)
            link(personal / name, packs / name)
            lock["skills"][name] = {"source": "owner/pack2", "sourceType": "github"}
        write_json(self.home / ".agents" / ".skill-lock.json", lock)

    def ref(self, name: str, via: str | None = None) -> str:
        return next(f.ref for f in claude_code.find_skills(self.home)
                    if claude_code.skill_name(f.path) == name and (via is None or f.origin.get("via") == via)
                    and (f.origin.get("applies") != "project" or f.origin.get("via") == "plugin"))

    def row(self, name: str) -> dict:
        found = next(f for f in claude_code.find_skills(self.home) if f.ref == self.ref(name))
        return {"origin_type": claude_code.SOURCE, "name": name, "origin": found.origin, "id": found.ref}

    def set_one(self, name: str, base: str, except_in: list[Path], rest: str = "off") -> None:
        self.sw.skills.set_apply(FakeJob(), self.row(name), base, [str(p) for p in except_in], self.rows(), rest)

    def where(self, name: str) -> dict:
        return self.sw.sets.where(self.ref(name))

    def preview(self, name: str, base: str, except_in: list[Path], rest: str = "off") -> dict:
        return self.sw.sets.preview(self.ref(name), base, [str(p) for p in except_in], rest)

    def choose(self, name: str, base: str, except_in: list[Path], rest: str = "off") -> list[dict]:
        return self.sw.sets.apply(FakeJob(), self.ref(name), base, [str(p) for p in except_in], rest)

    def state(self, name: str) -> tuple:
        """Where the skill is: its state everywhere, then in each project Claude Code knows."""
        snap = self.sw.skills.snapshot()
        everywhere = snap.value(snap.user, switches.SKILLS, name)
        return everywhere, tuple(snap.effective(p, switches.SKILLS, name) for p in snap.projects)


class SuiteTest(SetBase):
    def test_a_skill_whose_folder_holds_other_skills_leads_them_as_a_suite(self) -> None:
        for name in ("toolkit", "t2"):
            where = self.where(name)
            self.assertEqual((where["kind"], where["lead"]), ("suite", "toolkit"))
            self.assertEqual(sorted(m["name"] for m in where["members"]), ["t1", "t2", "t3"])
        self.assertTrue(all(m["follows"] for m in self.where("toolkit")["members"]))

    def test_a_skill_in_no_set_is_refused_with_the_reason(self) -> None:
        with self.assertRaisesRegex(ApiError, "not part of"):
            self.sw.sets.where(self.ref("own-a"))

    def test_skills_set_like_the_lead_follow_it_and_one_set_by_hand_keeps_its_own(self) -> None:
        self.set_one("t3", "off", [])
        t3_before = self.state("t3")
        before = switches.user_file(self.home).read_text(encoding="utf-8")
        changes = self.choose("toolkit", "off", [self.fake.proj_a])
        for name in ("toolkit", "t1", "t2"):
            self.assertEqual(self.sw.skills.where(self.row(name))["except_in"], [str(self.fake.proj_a)], name)
            self.assertEqual(self.state(name), self.state("toolkit"), name)
        self.assertEqual(self.state("t3"), t3_before, "a skill set by hand keeps its own setting")
        self.assertEqual(len({c["batch"] for c in changes}), 1, "one choice is one change to undo")
        self.sw.log.undo(changes[-1]["id"])
        self.assertEqual(json.loads(switches.user_file(self.home).read_text(encoding="utf-8")), json.loads(before))
        local = self.local(self.fake.proj_a)
        self.assertFalse(local.exists() and json.loads(local.read_text(encoding="utf-8")).get(switches.SKILLS))

    def test_a_skill_that_differs_in_only_one_project_keeps_its_own(self) -> None:
        self.set_one("t2", "on", [self.fake.proj_b])
        kept = self.state("t2")
        self.choose("toolkit", "off", [])
        self.assertEqual(self.state("t2"), kept)
        self.assertEqual(self.state("t1")[0], "off")

    def test_a_skill_set_back_the_same_way_follows_again(self) -> None:
        self.set_one("t1", "off", [])
        self.set_one("t1", "on", [])
        self.assertTrue(next(m for m in self.where("toolkit")["members"] if m["name"] == "t1")["follows"])
        self.choose("toolkit", "off", [])
        self.assertEqual(self.state("t1")[0], "off")

    def test_the_preview_names_what_moves_and_what_keeps_its_own_setting(self) -> None:
        self.set_one("t3", "off", [])
        preview = self.preview("toolkit", "off", [self.fake.proj_a])
        self.assertTrue(preview["allowed"], preview["reason"])
        text = " ".join(preview["steps"] + preview["notes"])
        self.assertIn("t1, t2", text)
        self.assertRegex(text, r"[Kk]eeps? its own.*t3")

    def test_the_preview_says_when_a_skill_set_by_hand_will_match_and_follow_from_then_on(self) -> None:
        self.set_one("t3", "off", [self.fake.proj_a])
        preview = self.preview("toolkit", "off", [self.fake.proj_a])
        self.assertIn("t3", " ".join(preview["notes"]))
        self.assertRegex(" ".join(preview["notes"]), "from then on")

    def test_the_suite_history_lists_its_own_choices_not_each_skill_switched_alone(self) -> None:
        self.set_one("t3", "off", [])
        changes = self.choose("toolkit", "off", [self.fake.proj_a])
        history = self.where("toolkit")["changes"]
        self.assertTrue(history)
        self.assertEqual({c["batch"] for c in history}, {changes[0]["batch"]})

    def test_a_suite_off_somewhere_and_user_only_elsewhere_starts_from_what_it_is_everywhere(self) -> None:
        self.set_one("toolkit", "off", [], rest="user")
        self.sw.skills.apply(FakeJob(), self.row("toolkit"), "off", str(self.fake.proj_a), self.rows())
        where = self.where("toolkit")
        self.assertEqual((where["rest"], where["start_rest"]), ("mixed", "user"))

    def test_saving_reads_the_suite_anew_so_a_skill_added_meanwhile_moves_too(self) -> None:
        self.preview("toolkit", "off", [])
        kit = self.tmp / "repos" / "toolkit"
        skill(kit / ".claude" / "skills" / "t4")
        link(self.home / ".claude" / "skills" / "t4", kit / ".claude" / "skills" / "t4")
        self.choose("toolkit", "off", [])
        self.assertEqual(self.state("t4")[0], "off")

    def test_a_choice_that_changes_nothing_is_refused(self) -> None:
        preview = self.preview("toolkit", "on", [])
        self.assertFalse(preview["allowed"])
        self.assertIn("already", preview["reason"])


class PackTest(SetBase):
    def test_a_pack_follows_the_setting_most_of_its_skills_share(self) -> None:
        self.set_one("pk3", "off", [], rest="user")
        where = self.where("pk1")
        self.assertEqual((where["kind"], where["lead"]), ("pack", None))
        self.assertEqual({m["name"]: m["follows"] for m in where["members"]}, {"pk1": True, "pk2": True, "pk3": False})
        kept = self.state("pk3")
        self.choose("pk2", "off", [])
        self.assertEqual((self.state("pk1")[0], self.state("pk2")[0]), ("off", "off"))
        self.assertEqual(self.state("pk3"), kept)

    def test_a_pack_of_one_skill_is_no_set(self) -> None:
        with self.assertRaises(ApiError):
            self.sw.sets.where(self.ref("packed"))


class PluginSetTest(SetBase):
    def plugin_state(self) -> tuple:
        snap = self.sw.skills.snapshot()
        p = next(p for p in claude_code.plugins(self.home) if p.id == "p1@m")
        return tuple(snap.effective(q, switches.PLUGINS, "p1@m", p.on_by_default()) for q in (None, *snap.projects))

    def test_a_plugin_skill_shows_its_plugin_with_every_skill_moving_and_no_user_only(self) -> None:
        where = self.where("d1")
        self.assertEqual((where["kind"], where["plugin"], where["user_only"]), ("plugin", "p1@m", False))
        self.assertTrue(all(m["follows"] for m in where["members"]))
        self.assertEqual(where["base"], "on")

    def test_on_only_in_one_project_and_undo_puts_every_entry_back(self) -> None:
        before = self.plugin_state()
        changes = self.choose("d1", "off", [self.fake.proj_a])
        snap = self.sw.skills.snapshot()
        for p in snap.projects:
            self.assertEqual(snap.effective(p, switches.PLUGINS, "p1@m", True), claude_code.project_key(p)
                             == claude_code.project_key(self.fake.proj_a), p)
        self.assertEqual(snap.effective(None, switches.PLUGINS, "p1@m", True), False)
        self.assertEqual(len({c["batch"] for c in changes}), 1)
        self.sw.log.undo(changes[0]["id"])
        self.assertEqual(self.plugin_state(), before)

    def test_from_only_in_one_project_to_on_except_another(self) -> None:
        self.choose("d1", "off", [self.fake.proj_a])
        self.choose("d1", "on", [self.fake.proj_b])
        snap = self.sw.skills.snapshot()
        self.assertTrue(snap.effective(None, switches.PLUGINS, "p1@m", True))
        self.assertTrue(snap.effective(self.fake.proj_a, switches.PLUGINS, "p1@m", True))
        self.assertFalse(snap.effective(self.fake.proj_b, switches.PLUGINS, "p1@m", True))

    def test_a_settings_file_that_cannot_be_read_stops_the_preview(self) -> None:
        self.local(self.fake.proj_a).parent.mkdir(parents=True, exist_ok=True)
        self.local(self.fake.proj_a).write_text("{not json", encoding="utf-8")
        preview = self.preview("d1", "off", [self.fake.proj_a])
        self.assertFalse(preview["allowed"])
        self.assertEqual(self.claude.calls, [])

    def test_user_only_is_refused_for_a_plugin(self) -> None:
        self.assertFalse(self.preview("d1", "off", [self.fake.proj_a], rest="user")["allowed"])

    def test_a_command_failing_partway_puts_back_what_was_written(self) -> None:
        before = self.plugin_state()
        real, calls = self.claude.__call__, []

        def fail_second(args, cwd):
            calls.append(args)
            if len(calls) == 2:
                return 1, {"outcome": "error", "message": "the stand-in was told to fail"}
            return real(args, cwd)

        self.sw.sets.plugins.cli = fail_second
        with self.assertRaisesRegex(ApiError, "told to fail"):
            self.choose("d1", "off", [self.fake.proj_a])
        self.assertEqual(self.plugin_state(), before)


class InventoryTest(SetBase):
    def test_the_skills_page_says_which_set_each_skill_belongs_to(self) -> None:
        rows = {(s["name"], s["via"]): s for s in self.service.inventory.list()["skills"]
                if s["applies"] != "project"}
        self.assertEqual(rows[("toolkit", "link")]["set"]["kind"], "suite")
        self.assertEqual(rows[("t1", "link")]["set"]["lead"], "toolkit")
        self.assertEqual(rows[("pk1", "pack")]["set"]["kind"], "pack")
        self.assertEqual(rows[("d1", "plugin")]["set"]["kind"], "plugin")
        self.assertIsNone(rows[("own-a", "own")]["set"])
