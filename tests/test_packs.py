"""Removing skills that a skill-pack installer put on the machine, through that installer, and putting them back.
The installer never really runs here: a stand-in plays its part on a fake home, the way the real one behaved in a
sandbox (removing deletes the shared copy, Claude Code's shortcut and the installer's record together)."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from skillcheck.runner import ProcResult, remove_tree
from skillcheck.service.packs import INSTALLER, Packs
from skillcheck.service.protocol import ApiError
from skillcheck.service.store import Store
from test_claude_code_sources import link, skill, write_json

AGENTS = ["codex", "claude-code"]


class FakeJob:
    def __init__(self) -> None:
        self.steps: list[str] = []

    def step(self, text: str, **_extra) -> None:
        self.steps.append(text)

    def cancelled(self) -> bool:
        return False


class FakeInstaller:
    """Stands in for `npx -y skills@<version> remove|add …`: changes the fake home as the real installer does."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.calls: list[list[str]] = []
        self.result: ProcResult | None = None      # set to make it fail without changing anything
        self.keep: set[str] = set()                # names it "forgets" to remove
        self.direct = False                        # add straight into Claude Code's folder, no shared copy

    def lock(self) -> dict:
        return json.loads((self.home / ".agents" / ".skill-lock.json").read_text(encoding="utf-8"))

    def __call__(self, cmd: list[str], timeout: int = 300, cwd=None, env=None, shims=True) -> ProcResult:
        self.calls.append(cmd)
        if self.result:
            return self.result
        verb, lock = cmd[3], self.lock()
        if verb == "remove":
            for name in [a for a in cmd[4:] if not a.startswith("-")]:
                if name in self.keep:
                    continue
                remove_tree(self.home / ".agents" / "skills" / name)
                (self.home / ".claude" / "skills" / name).unlink(missing_ok=True)
                lock["skills"].pop(name, None)
        else:
            repo = cmd[4]
            tools = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-a"]
            for name in [cmd[i + 1] for i, a in enumerate(cmd) if a == "--skill"]:
                if self.direct:     # what the real installer does when Claude Code is the only tool named
                    skill(self.home / ".claude" / "skills" / name)
                    lock["skills"][name] = {"source": repo, "sourceType": "github"}
                elif "claude-code" in tools:
                    add(self.home, name, repo, lock)
                else:               # other tools only: the shared copy, no shortcut for Claude Code
                    skill(self.home / ".agents" / "skills" / name)
                    lock["skills"][name] = {"source": repo, "sourceType": "github"}
        write_json(self.home / ".agents" / ".skill-lock.json", lock)
        return ProcResult(0, "Done!", "", 1.0)


def add(home: Path, name: str, repo: str, lock: dict) -> None:
    skill(home / ".agents" / "skills" / name)
    link(home / ".claude" / "skills" / name, home / ".agents" / "skills" / name)
    lock["skills"][name] = {"source": repo, "sourceType": "github", "skillPath": f"skills/{name}/SKILL.md"}


class PacksTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-packs-"))
        self.addCleanup(remove_tree, self.tmp)
        self.home = self.tmp / "home"
        lock = {"version": 3, "skills": {}, "lastSelectedAgents": AGENTS}
        for name in ("caveman", "lean-build", "verify-and-stop"):
            add(self.home, name, "JuliusBrussee/caveman", lock)
        add(self.home, "tdd", "mattpocock/skills", lock)
        write_json(self.home / ".agents" / ".skill-lock.json", lock)
        self.store = Store(self.tmp / "app" / "app.db")
        self.addCleanup(self.store.close)
        self.store.insert("usage_events", {"id": "e1", "name": "caveman", "kind": "command",
                                           "at": "2026-10-13T13:58:00Z", "cwd": "C:\\x", "session": "s"})
        self.installer = FakeInstaller(self.home)
        self.npx = "C:\\node\\npx.cmd"
        self.packs = Packs(self.store, self.home, self.tmp / "app", run=self.installer, npx=lambda: self.npx)

    def remove(self, names, repo="JuliusBrussee/caveman") -> dict:
        return self.packs.remove(FakeJob(), repo, names)

    # ------------------------------------------------------------------ what is listed
    def test_list_groups_skills_by_pack_with_their_runs(self) -> None:
        listed = self.packs.list()
        packs = {p["repo"]: p for p in listed["packs"]}
        self.assertEqual(sorted(packs), ["JuliusBrussee/caveman", "mattpocock/skills"])
        cave = {s["name"]: s for s in packs["JuliusBrussee/caveman"]["skills"]}
        self.assertEqual(sorted(cave), ["caveman", "lean-build", "verify-and-stop"])
        self.assertEqual(cave["caveman"], {"name": "caveman", "copy": True, "in_claude": True, "runs": 1})
        self.assertEqual(cave["lean-build"]["runs"], 0)
        self.assertTrue(listed["installer_ready"])
        self.assertEqual(listed["removed"], [])

    def test_list_says_when_the_installer_cannot_run(self) -> None:
        self.npx = None
        self.assertFalse(self.packs.list()["installer_ready"])

    def test_list_is_empty_without_an_installer_record(self) -> None:
        (self.home / ".agents" / ".skill-lock.json").unlink()
        self.assertEqual(self.packs.list()["packs"], [])

    # ------------------------------------------------------------------ refusing before anything runs
    def test_should_refuse_names_the_pack_does_not_hold(self) -> None:
        for names in (["tdd"], ["nope"], ["caveman", "caveman"], [], ["../etc"], ["a&calc"], "caveman"):
            with self.subTest(names=names), self.assertRaises(ApiError):
                self.remove(names)
        with self.assertRaises(ApiError):
            self.remove(["tdd"], repo="mattpocock/skills; rm")
        self.assertEqual(self.installer.calls, [])

    def test_should_not_run_anything_without_node(self) -> None:
        self.npx = None
        with self.assertRaises(ApiError) as e:
            self.remove(["caveman"])
        self.assertIn("Node", str(e.exception))
        self.assertEqual(self.installer.calls, [])
        self.assertTrue((self.home / ".agents" / "skills" / "caveman").is_dir())

    # ------------------------------------------------------------------ removing
    def test_remove_runs_the_pinned_installer_for_every_tool(self) -> None:
        self.remove(["caveman", "lean-build"])
        self.assertEqual(self.installer.calls,
                         [[self.npx, "-y", INSTALLER, "remove", "-g", "-y", "caveman", "lean-build"]])

    def test_remove_backs_up_first_then_reports_each_name_gone(self) -> None:
        result = self.remove(["caveman", "lean-build"])
        self.assertEqual(result["removed"], ["caveman", "lean-build"])
        self.assertEqual(result["left"], [])
        self.assertEqual(result["error"], "")
        backup = Path(result["backup"])
        self.assertTrue((backup / "caveman" / "SKILL.md").is_file())
        self.assertTrue((backup / "lean-build" / "SKILL.md").is_file())
        saved = json.loads((backup / "lock-entries.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(saved["skills"]), ["caveman", "lean-build"])
        self.assertTrue((self.home / ".agents" / "skills" / "verify-and-stop").is_dir())
        removed = self.packs.list()["removed"]
        self.assertEqual([(c["repo"], c["names"], c["agents"]) for c in removed],
                         [("JuliusBrussee/caveman", ["caveman", "lean-build"], AGENTS)])

    def test_remove_reports_what_the_installer_left_behind(self) -> None:
        self.installer.keep = {"lean-build"}
        result = self.remove(["caveman", "lean-build"])
        self.assertEqual(result["removed"], ["caveman"])
        self.assertEqual(result["left"], [{"name": "lean-build",
                                           "parts": ["its copy", "Claude Code's shortcut", "the installer's record"]}])
        self.assertEqual(self.packs.list()["removed"][0]["names"], ["caveman"])

    def test_a_failed_run_that_removed_nothing_is_an_error_and_records_nothing(self) -> None:
        self.installer.result = ProcResult(1, "", "\x1b[31mError: could not reach the registry\x1b[0m\n", 2.0)
        with self.assertRaises(ApiError) as e:
            self.remove(["caveman"])
        self.assertIn("could not reach the registry", str(e.exception))
        self.assertNotIn("\x1b", str(e.exception))
        self.assertEqual(self.packs.list()["removed"], [])

    def test_a_timeout_is_said_plainly(self) -> None:
        self.installer.result = ProcResult(-1, "", "timed out after 240s", 240.0, timed_out=True)
        with self.assertRaises(ApiError) as e:
            self.remove(["caveman"])
        self.assertIn("4 minutes", str(e.exception))

    # ------------------------------------------------------------------ putting back
    def test_put_back_reinstalls_the_same_names_for_the_saved_tools(self) -> None:
        change = self.remove(["caveman", "lean-build"])["change_id"]
        self.installer.calls.clear()
        result = self.packs.put_back(FakeJob(), change)
        self.assertEqual(self.installer.calls, [[self.npx, "-y", INSTALLER, "add", "JuliusBrussee/caveman",
                                                 "--skill", "caveman", "--skill", "lean-build", "-g",
                                                 "-a", "codex", "-a", "claude-code", "-y"]])
        self.assertEqual(result["back"], ["caveman", "lean-build"])
        self.assertEqual(result["missing"], [])
        self.assertTrue((self.home / ".claude" / "skills" / "caveman" / "SKILL.md").is_file())
        self.assertEqual(self.packs.list()["removed"], [])
        with self.assertRaises(ApiError):
            self.packs.put_back(FakeJob(), change)

    def test_put_back_gives_claude_code_back_only_what_it_loaded(self) -> None:
        shortcut = self.home / ".claude" / "skills"
        (shortcut / "lean-build").unlink()          # installed for other tools only: Claude Code never loaded it
        change = self.remove(["caveman", "lean-build"])["change_id"]
        self.installer.calls.clear()
        result = self.packs.put_back(FakeJob(), change)
        start = [self.npx, "-y", INSTALLER, "add", "JuliusBrussee/caveman"]
        self.assertEqual(self.installer.calls, [[*start, "--skill", "caveman", "-g", "-a", "codex", "-a", "claude-code", "-y"],
                                                [*start, "--skill", "lean-build", "-g", "-a", "codex", "-y"]])
        self.assertEqual(result["back"], ["caveman", "lean-build"])
        self.assertTrue((shortcut / "caveman" / "SKILL.md").is_file())
        self.assertFalse(os.path.lexists(shortcut / "lean-build"))
        # and the other way: a skill Claude Code loaded comes back for it, whatever tools the installer last used
        lock = self.installer.lock()
        write_json(self.home / ".agents" / ".skill-lock.json", {**lock, "lastSelectedAgents": ["codex"]})
        change = self.remove(["verify-and-stop"])["change_id"]
        self.installer.calls.clear()
        self.packs.put_back(FakeJob(), change)
        self.assertEqual(self.installer.calls, [[*start, "--skill", "verify-and-stop", "-g", "-a", "codex",
                                                 "-a", "claude-code", "-y"]])
        self.assertTrue((shortcut / "verify-and-stop" / "SKILL.md").is_file())

    def test_put_back_counts_a_skill_installed_straight_into_claude_code(self) -> None:
        change = self.remove(["caveman"])["change_id"]
        self.installer.direct = True
        result = self.packs.put_back(FakeJob(), change)
        self.assertEqual((result["back"], result["missing"]), (["caveman"], []))
        self.assertEqual(self.packs.list()["removed"], [])

    def test_put_back_refuses_tools_named_with_odd_characters(self) -> None:
        change = self.remove(["caveman"])["change_id"]
        self.store.update("pack_changes", change, {"agents": ["codex", "x&calc"]})
        self.installer.calls.clear()
        with self.assertRaises(ApiError):
            self.packs.put_back(FakeJob(), change)
        self.assertEqual(self.installer.calls, [])


class Sink:
    def write(self, text: str) -> None:
        pass

    def flush(self) -> None:
        pass


class ServiceWiringTest(unittest.TestCase):
    setUp = PacksTest.setUp

    def test_the_app_can_list_packs_and_is_refused_bad_names_at_once(self) -> None:
        from skillcheck.service.api import Service
        from skillcheck.service.protocol import Channel
        service = Service(Channel(Sink()), home=self.tmp / "svc", makers=[], claude_home=self.home)
        self.addCleanup(service.store.close)
        handlers = service.handlers()
        repos = [p["repo"] for p in handlers["packs.list"]({})["packs"]]
        self.assertEqual(repos, ["JuliusBrussee/caveman", "mattpocock/skills"])
        with self.assertRaises(ApiError):
            handlers["packs.remove"]({"repo": "JuliusBrussee/caveman", "names": ["tdd"]})
        self.assertEqual(service.jobs.list(), [])


if __name__ == "__main__":
    unittest.main()
