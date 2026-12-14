"""Every skill Claude Code can load on this machine, each labelled with where it applies (everywhere, or one
project) and where it came from (the user's own folder, a skill pack, the Claude.ai account, a plugin, a link
into a project). The scan reads a fake home folder, never the real ~/.claude."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skillcheck import claude_code, runner
from skillcheck.runner import remove_tree
from skillcheck.service.api import Service
from skillcheck.service.protocol import Channel


def skill(folder: Path, name: str | None = None, extra: str = "") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(f"---\nname: {name or folder.name}\ndescription: d\n---\nBody.{extra}\n",
                                     encoding="utf-8")
    return folder


def link(at: Path, target: Path) -> None:
    """A folder link, the way skill installers make them: a symlink, or a junction where symlinks need admin."""
    at.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(target, at, target_is_directory=True)
    except OSError:
        subprocess.run(["cmd", "/c", "mklink", "/J", str(at), str(target)], capture_output=True,
                       creationflags=runner.NO_WINDOW, check=True)


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


class FakeHome:
    """A home folder laid out like a real Claude Code user's."""

    def __init__(self, root: Path) -> None:
        self.home = root / "home"
        claude = self.home / ".claude"
        personal = claude / "skills"
        self.proj_a = root / "repos" / "proj-a"
        self.proj_b = root / "repos" / "proj-b"
        self.plugins = claude / "plugins" / "cache" / "m"

        skill(personal / "own-a")
        skill(personal / ".trash" / "old")                                 # Claude Code ignores hidden folders
        skill(self.home / ".agents" / "skills" / "packed")
        link(personal / "packed", self.home / ".agents" / "skills" / "packed")
        write_json(self.home / ".agents" / ".skill-lock.json",
                   {"version": 3, "skills": {"packed": {"source": "owner/pack", "sourceType": "github"}}})
        skill(personal / "synced" / "org_user" / "cloud-a")
        write_json(personal / "synced" / "org_user" / "manifest.json", {"skills": []})

        skill(self.proj_a / ".claude" / "skills" / "shared")
        skill(self.proj_a / ".claude" / "skills" / "only-a")
        skill(self.proj_a / "docs" / "stray")                              # not a skill folder Claude reads
        skill(self.proj_a / ".claude" / "worktrees" / "w1" / ".claude" / "skills" / "only-a")
        link(personal / "linked-proj", self.proj_a / ".claude" / "skills" / "shared")
        skill(self.proj_b / ".claude" / "skills" / "b1")
        link(self.proj_b / ".claude" / "skills" / "borrowed", self.proj_a / ".claude" / "skills" / "only-a")
        write_json(self.proj_b / ".claude" / "settings.json", {"enabledPlugins": {"projplug@m": True}})

        worktree = self.proj_a / ".claude" / "worktrees" / "w1"
        write_json(self.home / ".claude.json", {"projects": {
            self.home.as_posix(): {},                                      # home is listed as a project too
            self.proj_a.as_posix(): {},
            str(self.proj_a): {},                                          # the same project, other slashes
            worktree.as_posix(): {},
            (root / "repos" / "gone").as_posix(): {},
            self.proj_b.as_posix(): {},
        }})

        self.p1 = self.plugin("p1", "1.0", default=["d1"], manifest=["./extra/e1"])
        self.plugin("p2", "2.0", manifest="./.claude/skills/", under=".claude/skills", listed=["s1"])
        self.plugin("p3", "1.0", root_skill=True)
        self.plugin("off", "1.0", default=["x"])
        self.plugin("projplug", "1.0", default=["pp"])
        synced = claude / "plugins" / "synced" / "acct"                  # plugins from the Claude.ai account
        skill(synced / "uuid-1" / "skills" / "crit")
        write_json(synced / "uuid-1" / ".claude-plugin" / "plugin.json", {"name": "design"})
        skill(synced / "uuid-2" / "skills" / "nope")
        write_json(synced / "uuid-2" / ".claude-plugin" / "plugin.json", {"name": "offsync"})
        write_json(claude / "settings.json", {"enabledPlugins": {"p1@m": True, "p2@m": True, "p3@m": True,
                                                                  "off@m": False, "offsync@synced": False}})
        self.write_installed("1.0")

    def plugin(self, name: str, version: str, default: list[str] | None = None, manifest=None,
               under: str = "", listed: list[str] | None = None, root_skill: bool = False, extra: str = "") -> Path:
        root = self.plugins / name / version
        root.mkdir(parents=True, exist_ok=True)
        for d in default or []:
            skill(root / "skills" / d, extra=extra)
        for d in listed or []:
            skill(root / under / d, extra=extra)
        if isinstance(manifest, list):
            for p in manifest:
                skill(root / p, extra=extra)
        if manifest is not None:
            write_json(root / ".claude-plugin" / "plugin.json", {"name": name, "skills": manifest})
        if root_skill:
            skill(root, name=name, extra=extra)
        return root

    def write_installed(self, p1_version: str) -> None:
        def entry(name: str, version: str, **extra) -> list[dict]:
            return [{"scope": "user", "installPath": str(self.plugins / name / version), "version": version,
                     **extra}]

        write_json(self.home / ".claude" / "plugins" / "installed_plugins.json", {"version": 2, "plugins": {
            "p1@m": entry("p1", p1_version), "p2@m": entry("p2", "2.0"), "p3@m": entry("p3", "1.0"),
            "off@m": entry("off", "1.0"),
            "projplug@m": [{"scope": "project", "projectPath": str(self.proj_b),
                            "installPath": str(self.plugins / "projplug" / "1.0"), "version": "1.0"}],
        }})


class Base(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-cc-"))
        self.addCleanup(remove_tree, self.tmp)
        self.fake = FakeHome(self.tmp)

    def found(self) -> dict[str, dict]:
        return {f.ref: f.origin for f in claude_code.find_skills(self.fake.home)}

    def mine(self, rel: str) -> str:
        """The ref of a skill in the personal folder: the same one an import of that folder by path gives."""
        return f"{self.fake.home / '.claude' / 'skills'}#{rel}"


class FindSkillsTest(Base):
    def test_finds_exactly_the_skills_claude_code_loads(self):
        proj_a = claude_code.project_key(self.fake.proj_a)
        proj_b = claude_code.project_key(self.fake.proj_b)
        self.assertEqual(sorted(self.found()), sorted([
            self.mine("own-a"), self.mine("packed"), self.mine("synced/org_user/cloud-a"), self.mine("linked-proj"),
            f"project:{proj_a}#only-a", f"project:{proj_b}#b1", f"project:{proj_b}#borrowed",
            "plugin:p1@m#skills/d1", "plugin:p1@m#extra/e1", "plugin:p2@m#.claude/skills/s1", "plugin:p3@m#",
            "plugin:projplug@m#skills/pp", "plugin:design@synced#skills/crit",
        ]))

    def test_labels_say_where_each_skill_applies_and_where_it_came_from(self):
        f = self.found()
        proj_a = claude_code.project_key(self.fake.proj_a)
        proj_b = claude_code.project_key(self.fake.proj_b)

        def labels(ref: str) -> dict:
            return {k: v for k, v in f[ref].items() if k in ("applies", "project", "via", "repo", "plugin",
                                                             "linked_from")}

        self.assertEqual(labels(self.mine("own-a")), {"applies": "global", "via": "own"})
        self.assertEqual(labels(self.mine("packed")), {"applies": "global", "via": "pack", "repo": "owner/pack"})
        self.assertEqual(labels(self.mine("synced/org_user/cloud-a")), {"applies": "global", "via": "claude_ai"})
        self.assertEqual(labels(self.mine("linked-proj")),
                         {"applies": "global", "via": "project_link", "linked_from": str(self.fake.proj_a.resolve())})
        self.assertEqual(labels(f"project:{proj_a}#only-a"),
                         {"applies": "project", "project": str(self.fake.proj_a.resolve()), "via": "project"})
        self.assertEqual(labels("plugin:p1@m#extra/e1"), {"applies": "global", "via": "plugin", "plugin": "p1@m"})
        self.assertEqual(labels("plugin:projplug@m#skills/pp"),
                         {"applies": "project", "project": str(self.fake.proj_b.resolve()), "via": "plugin",
                          "plugin": "projplug@m"})
        self.assertEqual(labels("plugin:design@synced#skills/crit"),
                         {"applies": "global", "via": "plugin", "plugin": "design@synced"})
        self.assertNotIn(f"project:{proj_b}#pp", f)
        # a skill one project links from another loads in both, so each project lists it
        self.assertEqual(labels(f"project:{proj_b}#borrowed"),
                         {"applies": "project", "project": str(self.fake.proj_b.resolve()), "via": "project"})     # a project's plugin is labelled, not listed twice

    def test_a_missing_claude_setup_finds_nothing_rather_than_failing(self):
        empty = self.tmp / "empty-home"
        empty.mkdir()
        self.assertEqual(claude_code.find_skills(empty), [])


class ImportTest(Base):
    def setUp(self) -> None:
        super().setUp()
        self.service = Service(Channel(Sink()), home=self.tmp / "app-home", makers=[])
        self.addCleanup(self.service.store.close)
        self.ws = self.service.workspace
        env = {"USERPROFILE": str(self.fake.home), "HOME": str(self.fake.home)}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def rows(self) -> list[dict]:
        return self.service.store.all("SELECT * FROM skills ORDER BY origin_ref")

    def test_reimport_keeps_one_row_per_skill(self):
        first = self.ws.import_source(claude_code.SOURCE)
        again = self.ws.import_source(claude_code.SOURCE)
        self.assertEqual(len(first), 13)
        self.assertEqual(sorted(r["id"] for r in first), sorted(r["id"] for r in again))
        self.assertEqual(len(self.rows()), 13)

    def test_skills_imported_from_the_personal_folder_before_get_their_labels_without_a_copy(self):
        legacy = {r["origin_ref"]: r["id"] for r in self.ws.import_source("library")}
        self.assertNotIn("applies", self.rows()[0]["origin"])
        self.ws.import_source(claude_code.SOURCE)
        rows = {r["origin_ref"]: r for r in self.rows()}
        for ref, sid in legacy.items():
            self.assertEqual(rows[ref]["id"], sid)
            self.assertEqual(rows[ref]["origin"]["applies"], "global")
            versions = self.service.store.all("SELECT * FROM versions WHERE skill_id = ?", sid)
            self.assertEqual(len(versions), 1, ref)
        self.assertEqual(len(rows), 13)

    def test_a_plugin_update_is_a_new_version_of_the_same_skill(self):
        before = {r["origin_ref"]: r["id"] for r in self.ws.import_source(claude_code.SOURCE)}
        self.fake.plugin("p1", "1.1", default=["d1"], manifest=["./extra/e1"], extra=" Updated.")
        self.fake.write_installed("1.1")
        after = {r["origin_ref"]: r["id"] for r in self.ws.import_source(claude_code.SOURCE)}
        self.assertEqual(before, after)
        sid = after["plugin:p1@m#skills/d1"]
        self.assertEqual(len(self.service.store.all("SELECT * FROM versions WHERE skill_id = ?", sid)), 2)

    def test_install_refuses_plugin_and_project_skills(self):
        for r in self.ws.import_source(claude_code.SOURCE):
            v = self.ws.latest_version(r["id"])
            with mock.patch.object(self.service.checks, "latest_for_version", lambda _vid: {"verdict": "PASS"}):
                plan = self.service.installs.preview(v["id"])
            origin = r["origin"]
            reason = {"plugin": "plugin", "claude_ai": "Claude.ai"}.get(origin["via"]) or (
                "project" if origin["applies"] == "project" else None)
            if reason:
                self.assertEqual(plan["allowed"], "no", r["origin_ref"])
                self.assertIn(reason, plan["reason"])
            else:
                self.assertEqual(plan["allowed"], "yes", r["origin_ref"])


class Sink:
    def write(self, text: str) -> None:
        pass

    def flush(self) -> None:
        pass


if __name__ == "__main__":
    unittest.main()
