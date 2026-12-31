"""Skills with nothing worth changing: the mark, the choice between two versions, and what clears the mark."""
import ast
import sqlite3
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import test_make_improve as making
from skillcheck.service import settled as settled_module
from skillcheck.service.protocol import ApiError
from skillcheck.service.store import Store


# Runs programs, stores rows or reads files; what a checker finds doesn't depend on it.
PLUMBING = {"__init__.py", "claude_cli.py", "claude_models.py", "runner.py", "settings.py", "store.py",
            "workspace.py"}


def imports_of(path: Path) -> set[Path]:
    """The package's own modules that a module imports directly."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.level:
            base = path.parents[node.level - 1].joinpath(*(node.module or "").split("."))
            found |= {base.with_suffix(".py"), base / "__init__.py", *(base / f"{a.name}.py" for a in node.names)}
    return {p for p in found if p.is_file()}


class SettledTest(making.MakeImproveTest):
    # The borrowed set-up only: its own tests run in their own file.
    for _name in [n for n in dir(making.MakeImproveTest) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    def call(self, method, **params):
        return self.service.handlers()[method]({"skill_id": self.skill["id"], **params})

    def state(self) -> dict:
        return self.call("skills.get")["improve"]

    def improve(self, maker="noop") -> dict:
        self.check_latest()
        return self.service.improver.improve(self.job(), self.latest()["id"], maker, "")

    def offer(self) -> dict:
        """v2, made from the latest version and checked, waiting for a choice."""
        row = self.improve("fixer")
        check = self.service.checks.run(self.job(), row["to_version_id"])
        self.service.store.update("checks", check["id"], {"verdict": "PASS"})    # two checkers alone never say PASS
        return self.service.workspace.version(row["to_version_id"])

    def edit_source(self) -> None:
        src = self.tmp / "src" / "weak-skill"
        (src / "SKILL.md").write_text("do other stuff\n", encoding="utf-8")
        self.service.workspace.import_source(str(src))

    # ------------------------------------------------------------------ nothing to change
    def test_a_skill_never_improved_has_no_mark(self):
        self.check_latest()
        s = self.state()
        self.assertEqual((s["state"], s["why"]), ("open", ""))

    def test_improve_finding_nothing_leaves_a_mark_with_its_date_and_cost(self):
        row = self.improve()
        s = self.state()
        self.assertEqual((s["state"], s["at"], s["cost_usd"]), ("nothing", row["finished_at"], row["cost_usd"]))
        self.assertEqual(s["yours"]["number"], 1)
        self.assertIsNone(s["offered"])

    def test_a_failed_run_leaves_no_mark(self):
        self.improve("broken")
        self.assertEqual(self.state()["state"], "open")

    def test_a_maker_that_is_not_the_improve_step_leaves_no_mark(self):
        self.check_latest()
        skillopt = making.ScriptedMaker("skillopt", lambda folder: None)
        self.service.improver.improve_with(self.job(), self.latest()["id"], skillopt, "")
        self.assertEqual(self.state()["state"], "open")

    def test_improving_a_marked_version_needs_a_clear_yes(self):
        self.improve()
        with self.assertRaisesRegex(ApiError, "nothing worth changing"):
            self.call("improve.start", maker="noop")
        self.assertEqual(len(self.noop.calls), 1)
        self.assertEqual(self.call("improve.start", maker="noop", again=True)["kind"], "improve")
        self.service.jobs.wait_all(timeout=30)
        self.assertEqual(len(self.noop.calls), 2)

    def test_only_a_real_true_counts_as_the_yes(self):
        self.improve()
        with self.assertRaises(ApiError):
            self.call("improve.start", maker="noop", again="false")

    def test_a_workflow_does_not_pay_to_improve_a_marked_version(self):
        self.improve()
        row = self.service.pipelines.run(self.job(), self.skill["id"], self.service.pipelines.policy({"maker": "noop"}))
        self.assertEqual(row["status"], "nothing_to_change")
        self.assertEqual(len(self.noop.calls), 1)

    def test_a_workflow_that_finds_nothing_says_so_and_leaves_the_mark(self):
        row = self.service.pipelines.run(self.job(), self.skill["id"], self.service.pipelines.policy({"maker": "noop"}))
        self.assertEqual(row["status"], "nothing_to_change")
        self.assertEqual(self.state()["state"], "nothing")

    def test_a_run_whose_new_wording_could_not_be_tested_leaves_no_mark(self):
        """The rewrite was undone because the test failed, not because there was nothing worth changing."""
        self.check_latest()
        with mock.patch.object(self.service.improver, "_keep_picking",
                               lambda job, version, workdir, result: replace(result, untested=True)):
            row = self.service.improver.improve(self.job(), self.latest()["id"], "noop", "")
        self.assertEqual((row["status"], self.state()["state"]), ("no_change", "open"))

    # ------------------------------------------------------------------ runs over many skills
    def another(self, name: str) -> dict:
        src = self.tmp / "src" / name
        src.mkdir()
        (src / "SKILL.md").write_text(f"do {name}\n", encoding="utf-8")
        return self.service.workspace.import_source(str(src))[0]

    def test_a_run_over_many_skips_marked_and_waiting_skills_and_says_why(self):
        self.improve()
        marked, waiting, fresh = self.skill, self.another("waiting-skill"), self.another("fresh-skill")
        self.skill = waiting
        self.offer()
        checks = len(self.service.store.all("SELECT id FROM checks"))
        rows = self.service.pipelines.run_many(self.job(), [marked["id"], waiting["id"], fresh["id"]], {})
        self.assertEqual([(r["skill_id"], r["status"], r.get("why")) for r in rows[:2]],
                         [(marked["id"], "skipped", "nothing"), (waiting["id"], "skipped", "waiting")])
        self.assertEqual(rows[2]["status"], "incomplete")      # it ran
        self.assertEqual(self.service.pipelines.for_skill(marked["id"]), [])      # its last real run still shows
        ran = self.service.store.all("SELECT skill_id FROM checks c JOIN versions v ON v.id = c.version_id")
        self.assertEqual({r["skill_id"] for r in ran[checks:]}, {fresh["id"]})

    # ------------------------------------------------------------------ choosing between two versions
    def test_a_new_version_waits_for_a_choice(self):
        v2 = self.offer()
        s = self.state()
        self.assertEqual((s["state"], s["yours"]["number"], s["offered"]["id"]), ("waiting", 1, v2["id"]))
        self.assertEqual(s["yours"]["verdict"], "REVIEW")
        self.assertEqual(s["offered"]["verdict"], "PASS")
        self.assertTrue(s["summary"])

    def test_keeping_yours_makes_it_the_skill_again_everywhere(self):
        self.offer()
        self.call("skills.keep")
        got = self.call("skills.get")
        self.assertEqual(got["latest_version"]["number"], 1)
        self.assertEqual((got["latest_check"]["verdict"], got["stage"]), ("REVIEW", "needs_review"))
        self.assertEqual((got["improve"]["state"], got["improve"]["offered"]["number"]), ("kept", 2))
        self.assertEqual(self.latest()["number"], 1)
        self.assertEqual([v["number"] for v in got["versions"]], [2, 1])     # still there to go back to

    def test_keeping_yours_turns_down_every_version_offered_since(self):
        first = self.latest()
        self.offer()
        self.service.improver.improve(self.job(), first["id"], "toucher", "")
        self.assertEqual(self.latest()["number"], 3)
        self.call("skills.keep")
        self.assertEqual(self.latest()["number"], 1)

    def test_a_kept_version_is_not_improved_again_without_a_clear_yes(self):
        self.offer()
        self.call("skills.keep")
        with self.assertRaisesRegex(ApiError, "nothing worth changing"):
            self.call("improve.start")

    def test_reconsidering_offers_the_turned_down_version_again(self):
        v2 = self.offer()
        self.call("skills.keep")
        self.call("skills.reconsider")
        got = self.call("skills.get")
        self.assertEqual((got["improve"]["state"], got["improve"]["offered"]["id"]), ("waiting", v2["id"]))
        self.assertEqual((got["latest_version"]["id"], got["stage"]), (v2["id"], "approved"))

    def test_there_is_nothing_to_keep_or_reconsider_without_an_offer(self):
        self.check_latest()
        for method in ("skills.keep", "skills.reconsider"):
            with self.subTest(method), self.assertRaises(ApiError):
                self.call(method)

    def test_no_choice_is_taken_while_a_job_holds_the_skill(self):
        self.offer()
        self.service.jobs.busy = lambda _skill: True
        for method in ("skills.keep", "skills.reconsider"):
            with self.subTest(method), self.assertRaisesRegex(ApiError, "Another job"):
                self.call(method)

    def test_a_blocked_offer_says_so_and_can_still_be_turned_down(self):
        v2 = self.offer()
        check = self.service.checks.latest_for_version(v2["id"])
        self.service.store.update("checks", check["id"], {"verdict": "BLOCK"})
        self.assertEqual(self.state()["offered"]["verdict"], "BLOCK")
        self.call("skills.keep")
        self.assertEqual(self.state()["state"], "kept")

    def test_an_offer_not_checked_yet_has_no_verdict(self):
        self.improve("fixer")
        self.assertEqual(self.state()["offered"]["verdict"], "")

    def test_checking_a_turned_down_version_again_leaves_the_skill_where_it_was(self):
        v2 = self.offer()
        self.call("skills.keep")
        self.service.checks.run(self.job(), v2["id"])
        self.service.checks.score_again(self.skill["id"])
        self.assertEqual(self.service.workspace.skill(self.skill["id"])["stage"], "needs_review")

    # ------------------------------------------------------------------ installing
    def install(self, version: dict) -> None:
        self.service.settings.update({"install_root": str(self.tmp / "installed")})
        self.service.installs.install(version["id"], override=True)

    def test_installing_the_new_version_settles_the_choice(self):
        self.install(self.offer())
        s = self.state()
        self.assertEqual((s["state"], s["why"], s["yours"]["number"]), ("open", "installed", 2))

    def test_keeping_an_installed_version_leaves_it_installed(self):
        self.install(self.offer())
        self.service.improver.improve(self.job(), self.latest()["id"], "toucher", "")
        self.assertEqual(self.state()["yours"]["number"], 2)
        self.call("skills.keep")
        self.assertEqual(self.latest()["number"], 2)
        self.assertEqual(self.service.workspace.skill(self.skill["id"])["stage"], "installed")

    def test_installing_a_version_turned_down_earlier_takes_it_back(self):
        v2 = self.offer()
        self.call("skills.keep")
        self.install(v2)
        self.assertEqual(self.latest()["id"], v2["id"])
        self.assertEqual(self.state()["state"], "open")

    def test_undoing_an_install_goes_back_to_the_version_before_it(self):
        v1 = self.latest()
        self.check_latest()
        self.install(v1)
        self.install(self.offer())
        active = self.service.store.one("SELECT * FROM installs WHERE removed_at IS NULL")
        self.service.installs.uninstall(active["id"])
        s = self.state()
        self.assertEqual((s["state"], s["yours"]["number"]), ("waiting", 1))

    def test_an_untouched_source_is_not_a_change_after_installing_the_new_version_elsewhere(self):
        """The source and the skills folder can be different places; installing says nothing about the source."""
        v2 = self.offer()
        self.install(v2)
        self.service.workspace.import_source(str(self.source()))
        self.assertEqual((self.latest()["id"], len(self.call("skills.get")["versions"])), (v2["id"], 2))

    # ------------------------------------------------------------------ the skill's own folder
    def source(self) -> Path:
        return self.tmp / "src" / "weak-skill"

    def copy_into_source(self, version: dict) -> None:
        (self.source() / "SKILL.md").write_bytes((Path(version["path"]) / "SKILL.md").read_bytes())

    def test_a_folder_that_already_holds_the_new_version_makes_it_yours_without_a_copy(self):
        """Skills are imported from the folder they are installed into, so reading it again finds our own version."""
        v2 = self.offer()
        self.copy_into_source(v2)
        self.service.workspace.import_source(str(self.source()))
        got = self.call("skills.get")
        self.assertEqual(len(got["versions"]), 2)
        self.assertEqual((got["improve"]["state"], got["improve"]["why"], got["improve"]["yours"]["id"]),
                         ("open", "installed", v2["id"]))
        self.service.workspace.import_source(str(self.source()))
        self.assertEqual(len(self.call("skills.get")["versions"]), 2)

    def test_reading_the_folder_again_keeps_the_mark(self):
        v2 = self.offer()
        self.copy_into_source(v2)
        self.service.workspace.import_source(str(self.source()))
        self.improve()
        self.service.workspace.import_source(str(self.source()))
        self.assertEqual(self.state()["state"], "nothing")

    def test_putting_a_turned_down_version_in_the_folder_yourself_takes_it_back(self):
        v2 = self.offer()
        self.call("skills.keep")
        self.copy_into_source(v2)
        self.service.workspace.import_source(str(self.source()))
        self.assertEqual((self.latest()["id"], self.state()["state"]), (v2["id"], "open"))
        self.assertEqual(self.service.workspace.skill(self.skill["id"])["stage"], "approved")  # v2's verdict, not v1's

    def test_putting_the_old_text_back_in_the_folder_counts_as_a_change(self):
        v1, v2 = self.latest(), self.offer()
        self.copy_into_source(v2)
        self.service.workspace.import_source(str(self.source()))
        self.copy_into_source(v1)
        self.service.workspace.import_source(str(self.source()))
        self.assertEqual((self.latest()["number"], self.state()["yours"]["number"]), (3, 3))

    # ------------------------------------------------------------------ what clears the mark
    def marked(self):
        yield "nothing", self.improve
        yield "kept", lambda: (self.offer(), self.call("skills.keep"))

    def test_changing_the_skill_clears_either_mark(self):
        for how, mark in self.marked():
            with self.subTest(how):
                self.setUp()
                mark()
                self.assertEqual(self.state()["state"], how)
                self.edit_source()
                s = self.state()
                self.assertEqual((s["state"], s["why"]), ("open", "skill"))
                self.assertEqual(self.latest()["created_by"], "import")

    def test_changing_the_checks_clears_either_mark(self):
        for how, mark in self.marked():
            with self.subTest(how):
                self.setUp()
                mark()
                self.service.settings.update({"skip": []})
                s = self.state()
                self.assertEqual((s["state"], s["why"]), ("open", "checks"))
                self.assertEqual(self.latest()["number"], 1)      # what you turned down stays turned down

    def test_every_part_of_the_checks_counts(self):
        settled = self.service.settled
        before = settled.checks_key()
        self.assertEqual(before, settled.checks_key())
        recipe = Path(self.service.checks.recipes_dir) / "extra.json"
        recipe.parent.mkdir(parents=True, exist_ok=True)
        recipe.write_text("{}", encoding="utf-8")
        with_recipe = settled.checks_key()
        self.assertNotEqual(before, with_recipe)
        self.service.settings.update({"llm": True})
        self.assertNotEqual(with_recipe, settled.checks_key())

    def test_all_the_code_the_checks_use_counts_or_is_named_as_plumbing(self):
        """A module that decides findings and is missing here would leave stale marks after an update."""
        counted = set(settled_module.CHECK_CODE)
        self.assertLessEqual({"builtin.py", "live.py", "scoring.py", "briefs.py"}, {p.name for p in counted})
        used = set().union(*(imports_of(p) for p in counted))
        self.assertEqual({p.name for p in used - counted}, PLUMBING)

    def test_an_import_newer_than_the_offer_is_yours(self):
        self.offer()
        self.edit_source()
        s = self.state()
        self.assertEqual((s["state"], s["yours"]["number"]), ("open", 3))

    # ------------------------------------------------------------------ the list and older databases
    def test_the_board_gets_the_same_answer_as_the_skill_page(self):
        self.offer()
        row = next(s for s in self.service.handlers()["skills.list"]({}) if s["id"] == self.skill["id"])
        self.assertEqual(row["improve"], self.state())

    def test_a_database_from_before_the_mark_still_opens(self):
        path = self.tmp / "old.db"
        db = sqlite3.connect(path)
        db.execute("CREATE TABLE versions (id TEXT PRIMARY KEY, skill_id TEXT NOT NULL, number INTEGER NOT NULL, "
                   "path TEXT NOT NULL, parent_id TEXT, created_by TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', "
                   "digest TEXT NOT NULL, created_at TEXT NOT NULL)")
        db.execute("INSERT INTO versions VALUES ('v', 's', 1, 'p', NULL, 'import', '', 'd', 'now')")
        db.commit()
        db.close()
        store = Store(path)
        self.addCleanup(store.close)
        row = store.one("SELECT * FROM versions")
        self.assertEqual((row["turned_down_at"], row["settled"]), (None, None))


if __name__ == "__main__":
    unittest.main()
