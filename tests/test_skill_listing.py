"""What Claude was really shown about each skill, read from Claude Code's own logs."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from skillcheck.skill_listing import CUT, FULL, NAME_ONLY, Listings, hidden, parse, tokens


def line(content, names, when="2026-12-20T05:00:00Z", **over):
    sent = {"type": "skill_listing", "content": content, "names": names, "isInitial": True}
    sent.update(over.pop("sent", {}))
    return json.dumps({"type": "attachment", "attachment": sent, "timestamp": when, "cwd": r"C:\code\app",
                       "entrypoint": "claude-desktop", **over}, ensure_ascii=False).encode()


LIST = line("- a: Does a thing. Use when: asked.\n- b: Starts well but…\n- c\n- pack:d: Two\n"
            "- not a skill\nlines…\n- pack:e", ["a", "b", "c", "pack:d", "pack:e"])


class ReadingOneList(unittest.TestCase):
    def test_what_survived_of_each_description(self):
        self.assertEqual({"a": FULL, "b": CUT, "c": NAME_ONLY, "pack:d": CUT, "pack:e": NAME_ONLY}, parse(LIST).skills)

    def test_where_and_when_the_chat_ran(self):
        self.assertEqual((r"C:\code\app", "2026-12-20T05:00:00Z"), (parse(LIST).cwd, parse(LIST).seen_at))

    def test_additions_scripts_and_helpers_are_not_the_list_a_chat_starts_with(self):
        for name, other in {"addition": {"sent": {"isInitial": False}}, "script": {"entrypoint": "sdk-cli"},
                            "helper": {"isSidechain": True}}.items():
            with self.subTest(name):
                self.assertIsNone(parse(line("- a: x", ["a"], **other)))

    def test_a_changed_format_is_skipped_not_an_error(self):
        for bad in (b"", b'{"skill_listing"', b'["skill_listing"]', b'{"attachment": "skill_listing"}',
                    line("- a", None), line(None, ["a"]), line("- a", [1, {}]), line("", []),
                    line("- a", ["a"], when=5)):
            with self.subTest(bad[:40]):
                self.assertIsNone(parse(bad))


class FindingTheNewest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def log(self, name, *lines, age=0):
        f = self.root / "proj" / f"{name}.jsonl"
        f.parent.mkdir(exist_ok=True)
        f.write_bytes(b"\n".join(lines) + b"\n")
        os.utime(f, (1_800_000_000 - age, 1_800_000_000 - age))
        return f

    def test_the_chat_that_started_last_wins_even_if_an_older_one_is_still_in_use(self):
        self.log("old-but-busy", b"{}", line("- old", ["old"], when="2026-12-01T00:00:00Z"))
        self.log("newest", b"{}", line("- new", ["new"], when="2026-12-20T00:00:00Z"), age=500)
        self.assertEqual({"new": NAME_ONLY}, Listings(self.root).newest().skills)

    def test_a_small_models_shorter_list_does_not_stand_for_the_usual_one(self):
        self.log("main", line("- a: " + "x" * 900, ["a"], when="2026-12-19T00:00:00Z"))
        self.log("small-model", line("- a", ["a"], when="2026-12-20T00:00:00Z"))
        self.assertEqual({"a": FULL}, Listings(self.root).newest().skills)

    def test_no_logs_means_no_answer(self):
        self.assertIsNone(Listings(self.root / "missing").newest())
        self.log("empty", b"{}")
        self.assertIsNone(Listings(self.root).newest())

    def test_a_chat_that_starts_later_is_picked_up(self):
        listings = Listings(self.root)
        f = self.log("one", b"{}")
        self.assertIsNone(listings.newest())
        f.write_bytes(line("- a", ["a"]) + b"\n")
        self.assertEqual({"a": NAME_ONLY}, listings.newest().skills)


class WhatALineCosts(unittest.TestCase):
    def test_a_skill_only_the_user_can_start_costs_nothing(self):
        self.assertTrue(hidden({"disable-model-invocation": "true"}))
        self.assertEqual(0, tokens("a", {"description": "d" * 400, "disable-model-invocation": "true"}))

    def test_when_to_use_counts_and_what_is_cut_off_does_not(self):
        self.assertEqual(tokens("a", {"description": "d" * 101}), tokens("a", {"description": "d" * 50,
                                                                              "when_to_use": "w" * 50}))
        self.assertEqual(384, tokens("", {"description": "d" * 9000}))


if __name__ == "__main__":
    unittest.main()
