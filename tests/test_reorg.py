"""Retiring a global skill and moving it into a project. Each change is previewed first, never deletes anything
(a retired folder goes to the app's archive, a removed link leaves its target alone), can be undone, and keeps
the skill's history on its row. Everything runs in a fake home folder, never the real ~/.claude."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skillcheck import claude_code
from skillcheck.runner import is_link, remove_tree
from skillcheck.service.api import Service
from skillcheck.service.protocol import ApiError, Channel
from test_claude_code_sources import FakeHome, skill


class Sink:
    def write(self, text: str) -> None:
        pass

    def flush(self) -> None:
        pass


class FakeJob:
    def step(self, text: str, **_extra) -> None:
        pass

    def cancelled(self) -> bool:
        return False


class ReorgBase(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-reorg-"))
        self.addCleanup(remove_tree, self.tmp)
        self.fake = FakeHome(self.tmp)
        self.home = self.fake.home
        self.personal = self.home / ".claude" / "skills"
        patcher = mock.patch.dict(os.environ, {"USERPROFILE": str(self.home), "HOME": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.service = Service(Channel(Sink()), home=self.tmp / "app-home", makers=[])
        self.addCleanup(self.service.store.close)
        self.reorg = self.service.reorg
        self.service.workspace.import_source(claude_code.SOURCE)

    def row(self, folder: str) -> dict:
        return self.service.store.one("SELECT * FROM skills WHERE origin_ref = ?", f"{self.personal}#{folder}")

    def apply(self, folder: str, action: str, project: Path | None = None, mode: str = "copy") -> dict:
        return self.reorg.apply(FakeJob(), self.row(folder)["id"], action, str(project) if project else None, mode)

    def loaded(self) -> dict[str, Path]:
        return {f.ref: f.path for f in claude_code.find_skills(self.home)}


class RetireTest(ReorgBase):
    def test_retiring_your_own_skill_archives_its_folder_and_undo_puts_it_back(self) -> None:
        row = self.row("own-a")
        preview = self.reorg.preview(row["id"], "retire")
        self.assertTrue(preview["allowed"], preview["reason"])
        self.assertTrue(any("archive" in s.lower() for s in preview["steps"]))
        self.assertTrue(self.personal.joinpath("own-a").is_dir(), "a preview changes nothing")

        change = self.apply("own-a", "retire")
        self.assertFalse(os.path.lexists(self.personal / "own-a"))
        archived = Path(change["steps"][0]["dst"])
        self.assertTrue((archived / "SKILL.md").is_file())
        self.assertNotIn(row["origin_ref"], self.loaded())
        self.assertEqual(self.service.store.one("SELECT * FROM skills WHERE id = ?", row["id"])["origin"]["applies"],
                         "retired")

        self.reorg.undo(FakeJob(), change["id"])
        self.assertTrue((self.personal / "own-a" / "SKILL.md").is_file())
        self.assertFalse(archived.exists())
        self.assertEqual(self.service.store.one("SELECT * FROM skills WHERE id = ?", row["id"])["origin"]["applies"],
                         "global")

    def test_retiring_a_pack_skill_removes_only_claude_codes_link(self) -> None:
        canonical = self.home / ".agents" / "skills" / "packed"
        lock_before = (self.home / ".agents" / ".skill-lock.json").read_text(encoding="utf-8")
        change = self.apply("packed", "retire")
        self.assertFalse(os.path.lexists(self.personal / "packed"))
        self.assertTrue((canonical / "SKILL.md").is_file(), "the other tools' copy stays")
        self.assertEqual((self.home / ".agents" / ".skill-lock.json").read_text(encoding="utf-8"), lock_before)
        self.reorg.undo(FakeJob(), change["id"])
        self.assertTrue(is_link(self.personal / "packed"))
        self.assertEqual(os.path.realpath(self.personal / "packed"), os.path.realpath(canonical))

    def test_retiring_a_link_into_a_project_leaves_the_project_alone(self) -> None:
        shared = self.fake.proj_a / ".claude" / "skills" / "shared"
        self.apply("linked-proj", "retire")
        self.assertFalse(os.path.lexists(self.personal / "linked-proj"))
        self.assertTrue((shared / "SKILL.md").is_file())

    def test_a_pack_skill_put_back_by_its_installer_is_flagged(self) -> None:
        self.apply("packed", "retire")
        os.symlink(self.home / ".agents" / "skills" / "packed", self.personal / "packed", target_is_directory=True)
        listed = {s["id"]: s for s in self.service.handlers()["skills.list"]({})}
        self.assertTrue(listed[self.row("packed")["id"]]["returned"])


class ReturnedTest(ReorgBase):
    """The skills installer (1.8.1) re-creates Claude Code's links on an update, so a retired pack skill can come
    back. skillcheck's record must stay true to that: flagged, never silently re-labelled global, and never stuck."""

    def put_back(self) -> dict:
        change = self.apply("packed", "retire")
        os.symlink(self.home / ".agents" / "skills" / "packed", self.personal / "packed", target_is_directory=True)
        return change

    def test_an_import_leaves_a_returned_skill_retired_and_flagged(self) -> None:
        self.put_back()
        self.service.workspace.import_source(claude_code.SOURCE)
        row = self.row("packed")
        self.assertEqual(row["origin"]["applies"], "retired")
        self.assertTrue(self.reorg.returned(row))

    def test_a_returned_skill_can_be_retired_again(self) -> None:
        self.put_back()
        self.assertTrue(self.reorg.preview(self.row("packed")["id"], "retire")["allowed"])
        self.apply("packed", "retire")
        self.assertFalse(os.path.lexists(self.personal / "packed"))
        self.assertTrue((self.home / ".agents" / "skills" / "packed" / "SKILL.md").is_file())

    def test_undo_keeps_a_returned_skill_and_leaves_its_link_alone(self) -> None:
        change = self.put_back()
        before = os.lstat(self.personal / "packed").st_ino
        self.reorg.undo(FakeJob(), change["id"])
        self.assertEqual(self.row("packed")["origin"]["applies"], "global")
        self.assertEqual(os.lstat(self.personal / "packed").st_ino, before)


class MoveTest(ReorgBase):
    def test_moving_by_copy_puts_a_real_folder_in_the_project_and_keeps_the_row(self) -> None:
        row = self.row("own-a")
        change = self.apply("own-a", "move", self.fake.proj_b, "copy")
        dst = self.fake.proj_b / ".claude" / "skills" / "own-a"
        self.assertTrue((dst / "SKILL.md").is_file())
        self.assertFalse(is_link(dst))
        self.assertFalse(os.path.lexists(self.personal / "own-a"))
        moved = self.service.store.one("SELECT * FROM skills WHERE id = ?", row["id"])
        self.assertIn(moved["origin_ref"], self.loaded(), "the row's identity is the one an import finds")
        self.assertEqual(moved["origin"]["applies"], "project")
        before = self.service.store.one("SELECT COUNT(*) AS n FROM skills")["n"]
        self.service.workspace.import_source(claude_code.SOURCE)
        self.assertEqual(self.service.store.one("SELECT COUNT(*) AS n FROM skills")["n"], before)

        self.reorg.undo(FakeJob(), change["id"])
        self.assertFalse(os.path.lexists(dst))
        self.assertTrue((self.personal / "own-a" / "SKILL.md").is_file())
        self.assertEqual(self.service.store.one("SELECT * FROM skills WHERE id = ?", row["id"])["origin_ref"],
                         row["origin_ref"])

    def test_moving_a_pack_skill_by_link_points_the_project_at_the_installers_copy(self) -> None:
        self.apply("packed", "move", self.fake.proj_b, "link")
        dst = self.fake.proj_b / ".claude" / "skills" / "packed"
        self.assertTrue(is_link(dst))
        self.assertEqual(os.path.realpath(dst), os.path.realpath(self.home / ".agents" / "skills" / "packed"))
        self.assertFalse(os.path.lexists(self.personal / "packed"))

    def test_moving_your_own_skill_by_link_gives_it_a_home_outside_the_loaded_folder(self) -> None:
        change = self.apply("own-a", "move", self.fake.proj_b, "link")
        library = self.home / ".claude" / "skill-library" / "own-a"
        dst = self.fake.proj_b / ".claude" / "skills" / "own-a"
        self.assertTrue((library / "SKILL.md").is_file())
        self.assertEqual(os.path.realpath(dst), os.path.realpath(library))
        self.assertFalse(os.path.lexists(self.personal / "own-a"))

        self.reorg.undo(FakeJob(), change["id"])
        self.assertFalse(os.path.lexists(dst))
        self.assertFalse(os.path.lexists(library))
        self.assertTrue((self.personal / "own-a" / "SKILL.md").is_file())
        self.assertFalse(is_link(self.personal / "own-a"))

    def test_a_move_that_fails_partway_puts_everything_back(self) -> None:
        with mock.patch("skillcheck.reorg_ops.drop_link", side_effect=OSError("disk said no")):
            with self.assertRaises(ApiError):
                self.apply("packed", "move", self.fake.proj_b, "copy")
        self.assertFalse(os.path.lexists(self.fake.proj_b / ".claude" / "skills" / "packed"))
        self.assertTrue(is_link(self.personal / "packed"))
        self.assertEqual(self.service.store.one("SELECT COUNT(*) AS n FROM reorg_changes")["n"], 0)


class RefuseTest(ReorgBase):
    def refused(self, skill_id: str, action: str, project: Path | None = None) -> str:
        preview = self.reorg.preview(skill_id, action, str(project) if project else None)
        self.assertFalse(preview["allowed"])
        with self.assertRaises(ApiError):
            self.reorg.apply(FakeJob(), skill_id, action, str(project) if project else None, "copy")
        return preview["reason"]

    def by_via(self, via: str) -> dict:
        return next(r for r in self.service.store.all("SELECT * FROM skills") if r["origin"].get("via") == via)

    def test_plugin_claude_ai_and_project_skills_are_refused_with_the_reason(self) -> None:
        self.assertIn("plugin", self.refused(self.by_via("plugin")["id"], "retire"))
        self.assertIn("Claude.ai", self.refused(self.by_via("claude_ai")["id"], "retire"))
        self.assertIn("project", self.refused(self.by_via("project")["id"], "retire"))

    def test_a_move_never_overwrites_a_skill_already_in_the_project(self) -> None:
        skill(self.fake.proj_b / ".claude" / "skills" / "own-a")
        self.assertIn("already", self.refused(self.row("own-a")["id"], "move", self.fake.proj_b))

    def test_only_projects_claude_code_knows_are_offered_and_accepted(self) -> None:
        names = sorted(Path(p["path"]).name for p in self.reorg.projects())
        self.assertEqual(names, ["proj-a", "proj-b"])
        self.assertIn("project", self.refused(self.row("own-a")["id"], "move", self.tmp / "elsewhere"))

    def test_undo_refuses_when_the_old_place_is_taken_again(self) -> None:
        change = self.apply("own-a", "retire")
        skill(self.personal / "own-a")
        with self.assertRaises(ApiError):
            self.reorg.undo(FakeJob(), change["id"])


class UsageOverTimeTest(ReorgBase):
    def test_runs_before_a_retire_stay_with_the_old_skill_and_later_runs_go_to_the_project_copy(self) -> None:
        skill(self.fake.proj_a / ".claude" / "skills" / "own-a")
        self.service.workspace.import_source(claude_code.SOURCE)
        personal_row = self.row("own-a")
        project_row = self.service.store.one(
            "SELECT * FROM skills WHERE origin_ref = ?",
            f"project:{claude_code.project_key(self.fake.proj_a)}#own-a")
        logs = self.home / ".claude" / "projects" / "p"
        logs.mkdir(parents=True)

        def run(tool_id: str, at: str) -> str:
            return json.dumps({"type": "assistant", "timestamp": at, "cwd": str(self.fake.proj_a), "uuid": tool_id,
                               "message": {"content": [{"type": "tool_use", "id": tool_id, "name": "Skill",
                                                        "input": {"skill": "own-a"}}]}})

        (logs / "s.jsonl").write_text(run("before", "2020-01-01T00:00:00Z") + "\n", encoding="utf-8")
        self.apply("own-a", "retire")
        with (logs / "s.jsonl").open("a", encoding="utf-8") as f:
            f.write(run("after", "2099-01-01T00:00:00Z") + "\n")
        self.service.usage.scan(FakeJob())
        stats = self.service.usage.by_skill(self.service.store.all("SELECT * FROM skills"))
        self.assertEqual(stats[personal_row["id"]]["uses"], 1)
        self.assertEqual(stats[project_row["id"]]["uses"], 1)

    def test_an_undone_retire_still_gave_its_runs_to_the_project_copy_while_it_was_in_effect(self) -> None:
        skill(self.fake.proj_a / ".claude" / "skills" / "own-a")
        self.service.workspace.import_source(claude_code.SOURCE)
        personal_id = self.row("own-a")["id"]
        project_id = self.service.store.one("SELECT id FROM skills WHERE origin_ref = ?",
                                            f"project:{claude_code.project_key(self.fake.proj_a)}#own-a")["id"]
        change = self.apply("own-a", "retire")
        self.reorg.undo(FakeJob(), change["id"])
        self.service.store.update("reorg_changes", change["id"],
                                  {"at": "2030-01-01T00:00:00Z", "undone_at": "2040-01-01T00:00:00Z"})
        logs = self.home / ".claude" / "projects" / "p"
        logs.mkdir(parents=True)
        lines = [json.dumps({"type": "assistant", "timestamp": at, "cwd": str(self.fake.proj_a), "uuid": at,
                             "message": {"content": [{"type": "tool_use", "id": at, "name": "Skill",
                                                      "input": {"skill": "own-a"}}]}})
                 for at in ("2020-01-01T00:00:00Z", "2035-01-01T00:00:00Z", "2045-01-01T00:00:00Z")]
        (logs / "s.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.service.usage.scan(FakeJob())
        stats = self.service.usage.by_skill(self.service.store.all("SELECT * FROM skills"))
        self.assertEqual(stats[personal_id]["uses"], 2, "before the retire and after its undo")
        self.assertEqual(stats[project_id]["uses"], 1, "while the retire was in effect")


if __name__ == "__main__":
    unittest.main()
