"""Skills that name tools this computer no longer has. The case that started it: deep-research-plus v1 kept telling
Claude to use `sequential_thinking`, a tool server removed on 2026-10-13, and called its tools "Bifrost" tools after
the Bifrost gateway was gone. v3 fixed both. The real v1 and v3 are in tests/fixtures."""
from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from skillcheck.adapters.base import Context
from skillcheck.adapters.tools import BuiltinTools
from skillcheck.models import SkillResult
from skillcheck.scoring import score
from skillcheck.targets import load_skill
from skillcheck.tool_names import MAX_PROBLEMS, KnownTools, ServerDef, problems

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)
RECENT = "2026-12-20T10:00:00.000Z"
OLD = "2026-10-12T10:00:00.000Z"
GMAIL_NOW = "59667cfb-278e-4ebc-bbd7-f71528b49421"

# What Matt's logs held on 2026-12-21, cut down: sequential-thinking last seen before its removal.
SEEN = {
    "mcp__reddit-apify__reddit_search": RECENT,
    "mcp__firecrawl__firecrawl_scrape": RECENT,
    "mcp__youtube__searchVideos": RECENT,
    "mcp__youtube__getTranscripts": RECENT,
    "mcp__microsoft-learn__microsoft_docs_search": RECENT,
    "mcp__context7__query-docs": RECENT,
    "mcp__sequential-thinking__sequentialthinking": OLD,
    "mcp__claude_ai_Gmail__search_threads": OLD,
    "mcp__claude_ai_Gmail__get_thread": OLD,
    f"mcp__{GMAIL_NOW}__search_threads": RECENT,
    f"mcp__{GMAIL_NOW}__get_thread": RECENT,
    "mcp__gitnexus__query": OLD,
    "TodoWrite": OLD,
    "CronCreate": RECENT,
}
USER = ("reddit-apify", "firecrawl", "youtube", "microsoft-learn", "context7")


def known(seen=None, servers=None, retired=(), servers_seen=None) -> KnownTools:
    defs = [ServerDef(n, "") for n in USER] if servers is None else servers
    return KnownTools.build(SEEN if seen is None else seen, servers_seen or {}, defs, retired, NOW)


def rules(found) -> list[tuple[str, str]]:
    return sorted((p.rule, p.name) for p in found)


def fixture(version: str) -> dict[str, str]:
    folder = FIXTURES / f"deep-research-plus-{version}" / "deep-research-plus"
    return {f.name: f.read_text(encoding="utf-8") for f in folder.iterdir() if f.suffix == ".md"}


class DeepResearchPlus(unittest.TestCase):
    """The acceptance test: what the check must say about the real skill, before and after the fix."""

    def test_v1_is_flagged_for_the_removed_tool_and_the_retired_gateway(self):
        found = problems(fixture("v1"), known(retired=["Bifrost"]), everywhere=True)
        self.assertIn(("tool-gone", "sequential_thinking"), rules(found))
        self.assertIn(("retired-name", "Bifrost"), rules(found))

    def test_v1_is_flagged_for_the_removed_tool_even_with_no_retired_names(self):
        self.assertEqual([("tool-gone", "sequential_thinking")], rules(problems(fixture("v1"), known(),
                                                                                everywhere=True)))

    def test_v3_comes_back_clean(self):
        self.assertEqual([], rules(problems(fixture("v3"), known(retired=["Bifrost"]), everywhere=True)))

    def test_a_tool_that_is_back_only_in_one_project_still_flags_a_skill_used_everywhere(self):
        seen = {**SEEN, "mcp__sequential-thinking__sequentialthinking": RECENT}
        servers = [ServerDef(n, "") for n in USER] + [ServerDef("sequential-thinking", "ApplicationTemplate")]
        found = problems(fixture("v1"), known(seen, servers), everywhere=True)
        self.assertEqual([("tool-one-project", "sequential_thinking")], rules(found))
        self.assertIn("ApplicationTemplate", found[0].message)

    def test_a_project_skill_may_use_a_server_set_up_for_projects(self):
        seen = {**SEEN, "mcp__sequential-thinking__sequentialthinking": RECENT}
        servers = [ServerDef(n, "") for n in USER] + [ServerDef("sequential-thinking", "ApplicationTemplate")]
        self.assertEqual([], rules(problems(fixture("v1"), known(seen, servers), everywhere=False)))


class Names(unittest.TestCase):
    def check(self, text: str, **kw) -> list[tuple[str, str]]:
        return rules(problems({"SKILL.md": text}, known(**kw), everywhere=True))

    def test_a_full_tool_name_from_a_server_seen_before_but_not_since_is_gone(self):
        self.assertEqual([("tool-gone", "mcp__gitnexus__query")], self.check("Call `mcp__gitnexus__query` first."))

    def test_a_tool_that_moved_to_a_renamed_server_says_where_it_is_now(self):
        found = problems({"SKILL.md": "Use mcp__claude_ai_Gmail__search_threads."}, known(), everywhere=True)
        self.assertEqual([("tool-renamed", "mcp__claude_ai_Gmail__search_threads")], rules(found))
        self.assertIn(f"mcp__{GMAIL_NOW}__search_threads", found[0].message)

    def test_a_gone_tool_that_shares_only_its_name_with_another_server_is_gone_not_renamed(self):
        seen = {**SEEN, "mcp__oldsearch__search": OLD, "mcp__oldsearch__fetch_page": OLD,
                "mcp__webtools__search": RECENT, "mcp__docs__fetch_page": RECENT,
                "mcp__lonely__lookup": OLD, "mcp__other__lookup": RECENT}
        found = self.check("Use `mcp__oldsearch__search`, then `mcp__lonely__lookup`.", seen=seen)
        self.assertEqual([("tool-gone", "mcp__lonely__lookup"), ("tool-gone", "mcp__oldsearch__search")], found,
                         "its tools split across two servers, or one shared name, is no proof of a rename")

    def test_a_skill_full_of_names_is_judged_only_up_to_a_limit(self):
        text = "\n".join(f"Use `mcp__gone{i}__tool`." for i in range(5000))
        found = problems({"SKILL.md": text}, known(), everywhere=True)
        self.assertEqual(len(found), MAX_PROBLEMS)
        self.assertEqual(found[-1].line, MAX_PROBLEMS)

    def test_a_server_never_seen_and_not_set_up_here_is_reported(self):
        self.assertEqual([("tool-no-server", "mcp__ElevenLabs__text_to_sound_effects")],
                         self.check("Run mcp__ElevenLabs__text_to_sound_effects for each cue."))

    def test_a_server_set_up_here_but_never_seen_in_the_logs_is_not_judged(self):
        servers = [ServerDef(n, "") for n in USER] + [ServerDef("ElevenLabs", "")]
        self.assertEqual([], self.check("Run mcp__ElevenLabs__text_to_sound_effects.", servers=servers))

    def test_a_server_waiting_for_sign_in_still_counts_as_here(self):
        self.assertEqual([], self.check("Use mcp__claude_ai_Notion__search.",
                                        servers_seen={"claude.ai Notion": RECENT}))

    def test_tools_in_use_now_are_fine_however_they_are_written(self):
        text = ("Use `reddit_search`, `YouTube`, `firecrawl`, `microsoft_learn` and mcp__youtube__getTranscripts. "
                "Tools: mcp__context7__query-docs, mcp__firecrawl__*.")
        self.assertEqual([], self.check(text))

    def test_ordinary_words_in_backticks_are_never_flagged(self):
        self.assertEqual([], self.check("Write `report.html` to `research/<slug>/` and read `stats` and `query`."))

    def test_claude_codes_own_tools_are_never_called_gone(self):
        """The logs list only the tools that load on demand: one of Claude Code's own that became always loaded stops
        being listed (AskUserQuestion, last listed 2026-11-30, is still here), and Read was never listed at all."""
        seen = {**SEEN, "AskUserQuestion": OLD, "Workflow": OLD}
        self.assertEqual([], self.check("Track steps with `TodoWrite`, ask with `AskUserQuestion`, then `Workflow`.",
                                        seen=seen))

    def test_each_name_is_reported_once(self):
        self.assertEqual([("tool-gone", "mcp__gitnexus__query")],
                         self.check("mcp__gitnexus__query, then mcp__gitnexus__query again."))


class Retired(unittest.TestCase):
    def check(self, files: dict[str, str], retired=("Bifrost",)) -> list[tuple[str, str]]:
        return rules(problems(files, known(retired=list(retired)), everywhere=True))

    def test_a_retired_name_is_found_in_any_case_as_a_whole_word(self):
        self.assertEqual([("retired-name", "Bifrost")], self.check({"SKILL.md": "Ask the bifrost gateway."}))
        self.assertEqual([], self.check({"SKILL.md": "Bifrosting is not a word we match."}))

    def test_only_the_instructions_themselves_are_searched_for_retired_names(self):
        self.assertEqual([], self.check({"SKILL.md": "Do it.", "BACKLOG.md": "Bifrost returned nothing."}))

    def test_the_line_of_the_first_mention_is_given(self):
        [p] = problems({"SKILL.md": "One.\nTwo.\nUse Bifrost here.\nBifrost again."},
                       known(retired=["Bifrost"]), everywhere=True)
        self.assertEqual((p.file, p.line), ("SKILL.md", 3))


class Adapter(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def run_on(self, version: str, ctx: Context):
        folder = FIXTURES / f"deep-research-plus-{version}" / "deep-research-plus"
        return BuiltinTools().execute(load_skill(folder, folder.parent), ctx)

    def test_without_the_apps_log_records_it_is_skipped_not_guessed(self):
        r = self.run_on("v1", Context(out_dir=self.root))
        self.assertEqual("skipped", r.status)

    def test_skills_synced_from_claude_ai_are_skipped(self):
        r = self.run_on("v1", Context(out_dir=self.root, known_tools=known(), origin={"via": "claude_ai"}))
        self.assertEqual("skipped", r.status)

    def test_findings_are_worth_a_look_and_never_change_the_verdict(self):
        r = self.run_on("v1", Context(out_dir=self.root, known_tools=known(retired=["Bifrost"]),
                                      origin={"applies": "global", "via": "own"}))
        self.assertEqual("ok", r.status, r.reason)
        self.assertEqual({"low"}, {f.severity for f in r.findings})
        self.assertIsNone(r.score)
        result = SkillResult(skill=load_skill(FIXTURES / "deep-research-plus-v1" / "deep-research-plus",
                                              FIXTURES / "deep-research-plus-v1"), runs=[r])
        score(result)
        self.assertNotIn("tool", " ".join(result.verdict_reasons).lower())

    def test_v3_has_no_findings(self):
        r = self.run_on("v3", Context(out_dir=self.root, known_tools=known(retired=["Bifrost"]),
                                      origin={"applies": "global", "via": "own"}))
        self.assertEqual(("ok", []), (r.status, r.findings))


if __name__ == "__main__":
    unittest.main()
