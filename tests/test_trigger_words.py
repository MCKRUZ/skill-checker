"""Improve may shorten a description, but not by dropping the words people use to ask for the skill."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from skillcheck.adapters import ALL_ADAPTERS
from skillcheck.service.api import Service
from skillcheck.service.jobs import Job
from skillcheck.service.protocol import Channel
from skillcheck.service.store import new_id
from skillcheck.skill_listing import LISTING_LIMIT
from skillcheck.trigger_words import lost, words
from test_make_improve import FAST_TOOLS, ScriptedMaker, Sink, write_good

OLD = ('Turns "meeting notes" into action items for Jira and GitHub PRs, or for /standup. '
       "Works with csv-export files. Use when the user asks for action items.")


class FindingWords(unittest.TestCase):
    def test_it_finds_quoted_phrases_commands_names_and_acronyms(self):
        self.assertEqual(["meeting notes", "GitHub", "PR", "/standup", "csv-export"], words(OLD))

    def test_ordinary_capitals_are_not_trigger_words(self):
        self.assertEqual([], words("Use it. I think The notes are Good."))

    def test_everyday_hyphenated_words_and_emphasis_are_not_names(self):
        self.assertEqual(["deep-research", "context-mode"], words(
            "A self-contained, built-in, third-party, one-off write-up. Do NOT use it ALWAYS. "
            "Works with deep-research and context-mode."))


class LosingWords(unittest.TestCase):
    def test_a_shorter_description_that_drops_a_word_loses_it(self):
        new = {"description": "Turns meeting notes into actions for GitHub PRs, /standup and csv-export files."}
        self.assertEqual([], lost({"description": OLD}, new))
        self.assertEqual(["meeting notes", "PR"], lost({"description": OLD},
                                                       {"description": "Turns notes into actions for GitHub."
                                                        " /standup, csv-export."}))

    def test_moving_words_into_when_to_use_loses_nothing(self):
        new = {"description": "Turns notes into action items.",
               "when_to_use": 'For "meeting notes", GitHub PRs, /standup or csv-export files.'}
        self.assertEqual([], lost({"description": OLD}, new))

    def test_a_longer_description_is_not_checked(self):
        self.assertEqual([], lost({"description": "Tidies JSON notes."}, {"description": "Tidies notes, well. " * 3}))

    def test_words_past_the_cut_never_reached_claude(self):
        old = {"description": "Tidies notes. " + "x" * LISTING_LIMIT + " Works with JSON."}
        self.assertEqual([], lost(old, {"description": "Tidies notes. Use when asked."}))


TRIGGERED = """---
name: weak-skill
description: Formats CSV files into Markdown tables for GitHub. Use when the user asks for a "csv table".
---
# CSV to Markdown table
"""


def shortened(drop: bool):
    def edit(folder: Path) -> None:
        desc = "Makes Markdown tables." if drop else 'Makes Markdown tables from CSV for GitHub ("csv table").'
        (folder / "SKILL.md").write_text(f"---\nname: weak-skill\ndescription: {desc}\n---\n# Tables\n",
                                         encoding="utf-8")
    return edit


class TheImproveGuard(unittest.TestCase):
    """Uses the Improve tests' scripted maker: no real maker, no tokens."""

    def setUp(self) -> None:
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-words-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.fixer = ScriptedMaker("fixer", write_good)
        self.service = Service(Channel(Sink()), home=self.tmp / "home", makers=[self.fixer])
        self.addCleanup(self.service.store.close)
        self.service.settings.update({"skip": [a.id for a in ALL_ADAPTERS if a.id not in FAST_TOOLS],
                                      "maker": "fixer"})
        src = self.tmp / "src" / "weak-skill"
        src.mkdir(parents=True)
        (src / "SKILL.md").write_text(TRIGGERED, encoding="utf-8")
        self.skill = self.service.workspace.import_source(str(src))[0]
        self.service.checks.run(self.job(), self.latest()["id"])

    def job(self) -> Job:
        return Job(id=new_id("job"), kind="test", title="test", subject=self.skill["id"],
                   channel=self.service.channel)

    def latest(self) -> dict:
        return self.service.workspace.latest_version(self.skill["id"])

    def test_the_maker_is_told_which_words_to_keep(self):
        self.service.improver.improve(self.job(), self.latest()["id"], None, "")
        self.assertIn("CSV, GitHub, csv table", self.fixer.calls[0].brief)

    def test_a_shorter_description_that_drops_words_is_discarded(self):
        self.fixer.edit = shortened(drop=True)
        row = self.service.improver.improve(self.job(), self.latest()["id"], None, "")
        self.assertEqual("error", row["status"])
        self.assertIn("CSV, GitHub, csv table", row["error"])
        self.assertEqual(1, self.latest()["number"])

    def test_a_shorter_description_that_keeps_them_becomes_a_version(self):
        self.fixer.edit = shortened(drop=False)
        self.assertEqual("done", self.service.improver.improve(self.job(), self.latest()["id"], None, "")["status"])
        self.assertEqual(2, self.latest()["number"])


if __name__ == "__main__":
    unittest.main()
