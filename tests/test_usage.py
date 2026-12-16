"""Usage history: which skill each logged run belongs to, reading the session logs a piece at a time, and the
per-skill counts the board shows. A run credited to the wrong copy of a same-named skill would tell Matt to keep
the wrong one, so attribution is tested branch by branch."""
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from skillcheck import session_logs
from skillcheck.claude_code import Found
from skillcheck.runner import remove_tree
from skillcheck.service.api import Service
from skillcheck.service.protocol import Channel
from skillcheck.service.usage import NOT_IMPORTED, Usage

ALPHA = os.path.join(os.sep, "work", "alpha")
BETA = os.path.join(os.sep, "work", "beta")
ELSEWHERE = os.path.join(os.sep, "work", "gamma")
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


def row(id_: str, name: str, **origin) -> dict:
    return {"id": id_, "name": name, "origin": origin}


SKILLS = [
    row("own-tdd", "tdd", applies="global", via="own", rel="tdd"),
    row("plug-tdd", "tdd", applies="global", via="plugin", plugin="mattpocock-skills@claude-plugins-official",
        rel="skills/tdd"),
    row("alpha-tdd", "tdd", applies="project", via="project", project=ALPHA, rel="tdd"),
    row("alpha-slides", "ps-slides", applies="project", via="project", project=ALPHA, rel="ps-slides"),
    row("beta-slides", "ps-slides", applies="project", via="project", project=BETA, rel="ps-slides"),
    row("cai-docx", "docx", applies="global", via="claude_ai", rel="synced/acct/docx"),
    row("ckm", "ckm:design", applies="project", via="project", project=BETA, rel="design"),
    row("uiux-design", "ckm:design", applies="global", via="plugin", plugin="ui-ux-pro-max@ui-ux-pro-max-skill",
        rel="skills/design"),
    row("synced-term", "terminal", applies="global", via="plugin", plugin="desktop-commander@synced",
        rel="skills/terminal"),
]


class ResolveTest(unittest.TestCase):
    def resolve(self, name: str, cwd: str = ELSEWHERE) -> tuple[str, str | None]:
        return session_logs.resolve(name, cwd, SKILLS)

    def test_plugin_prefix_credits_that_plugins_skill(self) -> None:
        self.assertEqual(self.resolve("mattpocock-skills:tdd"), ("matched", "plug-tdd"))

    def test_plugin_prefix_matches_the_folder_when_the_name_differs(self) -> None:
        self.assertEqual(self.resolve("ui-ux-pro-max:design"), ("matched", "uiux-design"))

    def test_synced_plugin_prefix_credits_the_synced_plugin(self) -> None:
        self.assertEqual(self.resolve("desktop-commander:terminal"), ("matched", "synced-term"))

    def test_anthropic_skills_prefix_credits_the_claude_ai_skill(self) -> None:
        self.assertEqual(self.resolve("anthropic-skills:docx"), ("matched", "cai-docx"))

    def test_bare_name_runs_the_personal_skill_even_inside_a_project_that_has_one(self) -> None:
        # Claude Code's documented order: personal over project.
        self.assertEqual(self.resolve("tdd", ALPHA), ("matched", "own-tdd"))

    def test_bare_name_credits_the_project_skill_of_the_folder_it_ran_in(self) -> None:
        self.assertEqual(self.resolve("ps-slides", ALPHA), ("matched", "alpha-slides"))
        worktree = os.path.join(BETA, ".claude", "worktrees", "fix-123", "src")
        self.assertEqual(self.resolve("ps-slides", worktree), ("matched", "beta-slides"))

    def test_bare_name_outside_every_project_that_has_it_is_ambiguous(self) -> None:
        self.assertEqual(self.resolve("ps-slides", ELSEWHERE), ("ambiguous", None))

    def test_a_name_with_a_colon_matches_exactly_before_it_is_read_as_a_plugin(self) -> None:
        self.assertEqual(self.resolve("ckm:design", BETA), ("matched", "ckm"))

    def test_slash_commands_resolve_the_same_way_and_built_ins_match_nothing(self) -> None:
        self.assertEqual(self.resolve("/ps-slides", BETA), ("matched", "beta-slides"))
        self.assertEqual(self.resolve("/loop"), ("unmatched", None))
        self.assertEqual(self.resolve("/clear"), ("unmatched", None))


def tool_line(tool_id: str, skill: str, at: str | None, cwd: str, kind: str = "assistant") -> str:
    return json.dumps({"type": kind, "timestamp": at, "cwd": cwd, "sessionId": "s1", "uuid": "u-" + tool_id,
                       "message": {"role": "assistant", "content": [
                           {"type": "text", "text": "using a skill"},
                           {"type": "tool_use", "id": tool_id, "name": "Skill", "input": {"skill": skill}}]}})


def command_line(uuid: str, command: str, at: str, cwd: str, kind: str = "user", as_list: bool = False) -> str:
    text = f"<command-message>x</command-message>\n<command-name>{command}</command-name>\n<command-args></command-args>"
    content = [{"type": "text", "text": text}] if as_list else text
    return json.dumps({"type": kind, "timestamp": at, "cwd": cwd, "sessionId": "s1", "uuid": uuid,
                       "message": {"role": "user", "content": content}})


def noise_line() -> str:
    return json.dumps({"type": "user", "timestamp": "2026-12-01T00:00:00Z", "uuid": "n1",
                       "message": {"role": "user", "content": "please tidy the Skill list"}})


class LogsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-usage-"))
        self.addCleanup(remove_tree, self.tmp)
        self.root = self.tmp / "projects"
        self.project_dir = self.root / "C--work-alpha"
        self.project_dir.mkdir(parents=True)

    def write(self, path: Path, *lines: str, end: str = "\n") -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="") as f:
            f.write("\n".join(lines) + end)
        return path


class ReadTest(LogsTest):
    def test_only_real_runs_are_read_and_repeated_copies_of_a_line_are_not(self) -> None:
        log = self.write(self.project_dir / "s1.jsonl",
                         noise_line(),
                         tool_line("toolu_1", "tdd", "2026-12-01T10:00:00Z", ALPHA),
                         tool_line("toolu_1", "tdd", None, ALPHA, kind="api-request-blob"),
                         command_line("c1", "/ps-slides", "2026-12-02T10:00:00Z", ALPHA),
                         command_line("c2", "/ps-slides", "2026-12-02T10:00:00Z", ALPHA, kind="attachment"),
                         command_line("c3", "/tdd", "2026-12-03T10:00:00Z", ALPHA, as_list=True))
        events, offset = session_logs.read_new(log, 0)
        self.assertEqual([(e.id, e.name, e.kind) for e in events],
                         [("toolu_1", "tdd", "claude"), ("c1#0", "ps-slides", "command"),
                          ("c3#0", "tdd", "command")])
        self.assertEqual(offset, log.stat().st_size)
        self.assertEqual(events[0].at, "2026-12-01T10:00:00Z")
        self.assertEqual(events[0].cwd, ALPHA)

    def test_a_line_still_being_written_is_left_for_the_next_read(self) -> None:
        log = self.write(self.project_dir / "s1.jsonl", tool_line("toolu_1", "tdd", "2026-12-01T10:00:00Z", ALPHA))
        half = tool_line("toolu_2", "tdd", "2026-12-01T11:00:00Z", ALPHA)
        self.write(log, half[:40], end="")
        events, offset = session_logs.read_new(log, 0)
        self.assertEqual([e.id for e in events], ["toolu_1"])
        self.write(log, half[40:])
        more, _ = session_logs.read_new(log, offset)
        self.assertEqual([e.id for e in more], ["toolu_2"])

    def test_helper_agent_logs_are_found_too(self) -> None:
        self.write(self.project_dir / "s1.jsonl", noise_line())
        self.write(self.project_dir / "s1" / "subagents" / "agent-a.jsonl", noise_line())
        self.write(self.project_dir / "s1" / "subagents" / "workflows" / "wf_1" / "agent-b.jsonl", noise_line())
        names = sorted(p.name for p in session_logs.log_files(self.root))
        self.assertEqual(names, ["agent-a.jsonl", "agent-b.jsonl", "s1.jsonl"])

    def test_worktree_folders_fold_into_their_project(self) -> None:
        cwd = os.path.join(ALPHA, ".claude", "worktrees", "fix-1", "src")
        self.assertEqual(session_logs.project_of(cwd), ALPHA)
        self.assertEqual(session_logs.project_of(ALPHA), ALPHA)


class Sink:
    def write(self, text: str) -> None:
        pass

    def flush(self) -> None:
        pass


class FakeJob:
    def __init__(self) -> None:
        self.steps: list[str] = []

    def step(self, text: str, **_extra) -> None:
        self.steps.append(text)

    def cancelled(self) -> bool:
        return False


class UsageStoreTest(LogsTest):
    def setUp(self) -> None:
        super().setUp()
        self.service = Service(Channel(Sink()), home=self.tmp / "home", makers=[])
        self.addCleanup(self.service.store.close)
        self.usage = Usage(self.service.store, self.root, pause=0)

    def scan(self) -> dict:
        return self.usage.scan(FakeJob())

    def test_scanning_again_adds_only_what_is_new(self) -> None:
        log = self.write(self.project_dir / "s1.jsonl", tool_line("toolu_1", "tdd", "2026-12-01T10:00:00Z", ALPHA))
        self.assertEqual(self.scan()["new_runs"], 1)
        self.assertEqual(self.scan()["new_runs"], 0)
        self.write(log, tool_line("toolu_2", "tdd", "2026-12-02T10:00:00Z", ALPHA))
        self.assertEqual(self.scan()["new_runs"], 1)

    def test_history_copied_into_a_resumed_session_is_counted_once(self) -> None:
        first = tool_line("toolu_1", "tdd", "2026-12-01T10:00:00Z", ALPHA)
        self.write(self.project_dir / "s1.jsonl", first)
        self.write(self.project_dir / "s2.jsonl", first, tool_line("toolu_2", "tdd", "2026-12-02T10:00:00Z", ALPHA))
        self.scan()
        stats = self.usage.by_skill(SKILLS, now=NOW)
        self.assertEqual(stats["own-tdd"]["uses"], 2)

    def test_a_log_that_shrank_is_read_again_from_the_start(self) -> None:
        log = self.write(self.project_dir / "s1.jsonl", tool_line("toolu_1", "tdd", "2026-12-01T10:00:00Z", ALPHA),
                         tool_line("toolu_2", "tdd", "2026-12-02T10:00:00Z", ALPHA))
        self.scan()
        log.write_text(tool_line("toolu_3", "tdd", "2026-12-03T10:00:00Z", ALPHA) + "\n", encoding="utf-8")
        self.assertEqual(self.scan()["new_runs"], 1)
        self.assertEqual(self.usage.by_skill(SKILLS, now=NOW)["own-tdd"]["uses"], 3)

    def test_counts_windows_and_projects(self) -> None:
        worktree = os.path.join(ALPHA, ".claude", "worktrees", "fix-1")
        self.write(self.project_dir / "s1.jsonl",
                   tool_line("t1", "ps-slides", "2026-12-13T10:00:00Z", ALPHA),          # 1 day ago
                   command_line("c1", "/ps-slides", "2026-11-20T10:00:00Z", worktree),   # 24 days ago
                   tool_line("t2", "ps-slides", "2026-10-01T10:00:00Z", ALPHA),          # 74 days ago
                   tool_line("t3", "ps-slides", "2026-08-01T10:00:00Z", ALPHA),          # 135 days ago
                   tool_line("t4", "ps-slides", "2026-12-10T10:00:00Z", ELSEWHERE),      # ambiguous
                   tool_line("t5", "loop", "2026-12-10T10:00:00Z", ALPHA))               # built in
        self.scan()
        stats = self.usage.by_skill(SKILLS, now=NOW)
        alpha = stats["alpha-slides"]
        self.assertEqual((alpha["uses"], alpha["uses_30d"], alpha["uses_60d"], alpha["uses_90d"]), (4, 2, 2, 3))
        self.assertEqual((alpha["by_claude"], alpha["by_command"]), (3, 1))
        self.assertEqual(alpha["last_used"], "2026-12-13T10:00:00Z")
        self.assertEqual(alpha["projects"], [{"project": ALPHA, "name": "alpha", "uses": 4}])
        self.assertNotIn("beta-slides", stats)
        summary = self.usage.summary(SKILLS)
        self.assertEqual(summary["runs"], 6)
        self.assertEqual(summary["matched"], 4)
        self.assertEqual(summary["ambiguous"], [{"name": "ps-slides", "uses": 1}])
        self.assertEqual(summary["unmatched"], [{"name": "loop", "uses": 1}])
        self.assertEqual(summary["first_run"], "2026-08-01T10:00:00Z")

    def test_a_run_of_a_skill_that_is_not_imported_is_never_credited_to_a_lower_copy(self) -> None:
        # Claude Code runs the personal copy; the import skipped it (too large), so only the project copy is a row.
        personal = Found(path=Path(ELSEWHERE), rel="ps-slides", ref="personal#ps-slides",
                         origin={"applies": "global", "via": "project_link"})
        usage = Usage(self.service.store, self.root, loaded=lambda: [personal], pause=0)
        self.write(self.project_dir / "s1.jsonl", tool_line("t1", "ps-slides", "2026-12-13T10:00:00Z", ALPHA))
        usage.scan(FakeJob())
        stats = usage.by_skill(SKILLS, now=NOW)
        self.assertNotIn("alpha-slides", stats)
        self.assertEqual(usage.summary(SKILLS)["not_imported"], [{"name": "ps-slides", "uses": 1}])
        # The run still counts for that skill, kept by where Claude Code found it, so its row can show it.
        outside = stats[NOT_IMPORTED + "personal#ps-slides"]
        self.assertEqual((outside["uses"], outside["uses_30d"], outside["last_used"]), (1, 1, "2026-12-13T10:00:00Z"))
        self.assertEqual(usage.summary(SKILLS)["matched"], 0)
        imported = row("own-slides", "ps-slides", applies="global", via="project_link", rel="ps-slides")
        stats = usage.by_skill([*SKILLS, {**imported, "origin_ref": "personal#ps-slides"}], now=NOW)
        self.assertEqual(stats["own-slides"]["uses"], 1)

    def test_history_stays_after_claude_code_deletes_an_old_log(self) -> None:
        log = self.write(self.project_dir / "s1.jsonl", tool_line("toolu_1", "tdd", "2026-12-01T10:00:00Z", ALPHA))
        self.scan()
        log.unlink()
        self.scan()
        self.assertEqual(self.usage.by_skill(SKILLS, now=NOW)["own-tdd"]["uses"], 1)


class ServiceUsageTest(LogsTest):
    def test_the_skill_list_carries_usage_and_a_scan_runs_as_a_job(self) -> None:
        claude_home = self.tmp / "claude-home"
        self.root = claude_home / ".claude" / "projects"
        self.project_dir = self.root / "C--work-alpha"
        service = Service(Channel(Sink()), home=self.tmp / "home", makers=[], claude_home=claude_home)
        self.addCleanup(service.store.close)
        src = self.tmp / "src" / "tidy"
        src.mkdir(parents=True)
        (src / "SKILL.md").write_text("---\nname: tidy\ndescription: Tidies lists.\n---\nSort.\n", encoding="utf-8")
        skill = service.workspace.import_source(str(src))[0]
        self.write(self.project_dir / "s1.jsonl", tool_line("toolu_1", "tidy", "2026-12-01T10:00:00Z", ALPHA))
        handlers = service.handlers()
        service.usage.pause = 0.5                                       # keep the scan running for the second ask
        job = handlers["usage.scan"]({})
        self.assertEqual(handlers["usage.scan"]({})["id"], job["id"])       # a second ask joins the running scan
        service.jobs.wait_all(10)
        self.assertEqual(service.jobs.get(job["id"]).status, "done")
        listed = {s["id"]: s for s in handlers["skills.list"]({})}
        self.assertEqual(listed[skill["id"]]["usage"]["uses"], 1)
        self.assertEqual(handlers["usage.summary"]({})["runs"], 1)


if __name__ == "__main__":
    unittest.main()
