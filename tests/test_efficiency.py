"""What a skill costs to run: the efficiency checker, and the promise that it never changes a verdict."""
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path

from skillcheck.adapters import build
from skillcheck.adapters.base import Context
from skillcheck.adapters.efficiency import BuiltinEfficiency
from skillcheck.models import Finding, SkillResult, ToolRun
from skillcheck.scoring import score
from skillcheck.targets import load_skill

DESC = "Turns meeting notes into a short list of actions. Use when the user asks for action items."
PARA = ("Read the notes once from start to finish, then write one line for each action that somebody agreed to do. "
        "Put the owner first and the date last, and leave out anything that was only discussed and never agreed. ")
TOC = "## Contents\n- [One](#one)\n- [Two](#two)\n- [Three](#three)\n\n"
LONG = "\n".join(f"Line {i} of the guide." for i in range(130))


class SkillCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def skill(self, body="Do the thing.", desc=DESC, extra="", files=None):
        d = self.root / "notes"
        d.mkdir(exist_ok=True)
        (d / "SKILL.md").write_text(f"---\nname: notes\ndescription: {desc}\n{extra}---\n{body}\n", encoding="utf-8")
        for rel, text in (files or {}).items():
            p = d / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        return load_skill(d, self.root)

    def run_on(self, **kw):
        return BuiltinEfficiency().execute(self.skill(**kw), Context(out_dir=self.root))

    def rules(self, **kw):
        r = self.run_on(**kw)
        self.assertEqual("ok", r.status, r.reason)
        return [f.rule for f in r.findings]


class NeverChangesTheVerdict(SkillCase):
    """A costly skill is not a dangerous one: the checker informs, the verdict rests on the others."""

    def result(self, *runs):
        return SkillResult(skill=self.skill(), runs=list(runs))

    def base_runs(self):
        crit = Finding(tool="a", severity="critical", title="x", category="exfiltration", file="SKILL.md", line=3)
        sec = [ToolRun(tool=t, display=t, kind="security") for t in "abc"]
        yield "pass", sec + [ToolRun(tool="q", display="q", kind="quality", score=90)]
        yield "review", sec + [ToolRun(tool="q", display="q", kind="quality", score=40)]
        yield "block", [replace(r, findings=[crit]) for r in sec]
        yield "incomplete", sec[:1]

    def test_the_verdict_its_reasons_and_the_other_scores_stay_the_same(self):
        costly = self.run_on(desc=DESC + " and more" * 300, body=(PARA * 2 + "\n\n") * 120,
                             extra="")
        self.assertGreaterEqual(len(costly.findings), 3)
        self.assertLess(costly.score, 50)
        for name, runs in self.base_runs():
            with self.subTest(name):
                without, with_it = self.result(*runs), self.result(*runs, costly)
                score(without)
                score(with_it)
                self.assertEqual(without.verdict, with_it.verdict)
                self.assertEqual(without.verdict_reasons, with_it.verdict_reasons)
                for key in ("security", "quality", "reputation", "live", "clusters", "flagging_tools"):
                    self.assertEqual(without.scores[key], with_it.scores[key], key)
                self.assertIsNone(without.scores["efficiency"])
                self.assertEqual(costly.score, with_it.scores["efficiency"])

    def test_every_finding_is_filed_under_efficiency(self):
        r = self.run_on(desc=DESC + " and more" * 300, body=(PARA * 2 + "\n\n") * 120)
        self.assertEqual({"efficiency"}, {f.category for f in r.findings})

    def test_it_runs_in_every_check(self):
        self.assertIn("builtin-efficiency", [a.id for a in build(Context(out_dir=self.root))])


class TheDescription(SkillCase):
    def test_a_short_one_is_fine(self):
        r = self.run_on()
        self.assertEqual([], r.findings)
        self.assertEqual(100, r.score)

    def test_a_long_one_costs_in_every_chat(self):
        self.assertEqual(["long-description"], self.rules(desc=DESC + " more" * 120))

    def test_past_the_limit_the_end_is_never_seen(self):
        self.assertEqual(["description-cut-off"], self.rules(desc=DESC + " more" * 320))

    def test_when_to_use_counts_toward_the_same_limit(self):
        self.assertEqual(["description-cut-off"],
                         self.rules(desc="d" * 900, extra=f"when_to_use: {'w' * 900}\n"))

    def test_a_skill_hidden_from_the_list_costs_nothing_there(self):
        r = self.run_on(desc=DESC + " more" * 320, extra="disable-model-invocation: true\n")
        self.assertEqual([], r.findings)
        self.assertEqual(0, r.metrics["tokens_every_chat"])

    def test_a_description_must_say_when_to_use_the_skill(self):
        """Claude picks a skill from its description alone, so one that only says what the skill does leaves Claude
        guessing when it applies."""
        self.assertEqual(["no-when-in-description"], self.rules(desc="Turns meeting notes into a list of actions."))
        for words in (DESC, "Turns notes into actions. Triggers on: action items, follow-ups.",
                      "Turns notes into actions, whenever someone pastes meeting notes.",
                      "Turns notes into actions. Not for transcripts."):
            with self.subTest(words):
                self.assertEqual([], self.rules(desc=words))

    def test_a_when_to_use_field_says_when(self):
        self.assertEqual([], self.rules(desc="Turns notes into actions.", extra="when_to_use: After a meeting.\n"))

    def test_a_skill_the_user_starts_by_hand_need_not_be_listed(self):
        for words in ("Use only when the user explicitly asks for /notes.", "Manual only. Tidies notes.",
                      "Tidies notes. Never run this automatically."):
            with self.subTest(words):
                self.assertEqual(["hand-started-but-listed"], self.rules(desc=words))
                self.assertEqual([], self.rules(desc=words, extra="disable-model-invocation: true\n"))


class TheInstructions(SkillCase):
    def test_what_is_lost_when_a_long_chat_is_shortened(self):
        body = "\n\n".join(f"{i}. {PARA}" for i in range(150))
        r = self.run_on(body=body)
        self.assertEqual(["lost-in-long-chats"], [f.rule for f in r.findings])
        kept = body.splitlines()[r.findings[0].line - 1:]
        self.assertGreater(len("\n".join(kept)), 1000)          # it points at where the loss starts
        self.assertGreater(r.findings[0].line, 100)

    def test_the_bigger_the_body_the_lower_the_score(self):
        small = self.run_on(body="\n\n".join(f"{i}. {PARA}" for i in range(110))).score
        big = self.run_on(body="\n\n".join(f"{i}. {PARA}" for i in range(300))).score
        self.assertLess(big, small)

    def test_when_to_use_belongs_in_the_description(self):
        self.assertEqual(["when-to-use-in-body"], self.rules(body="## When to use this skill\n- for notes\n"))
        self.assertEqual(["when-to-use-in-body"], self.rules(body="## When to Use\n- for notes\n"))

    def test_choosing_between_parts_of_the_skill_is_not_that(self):
        for head in ("## When to use each template", "## When NOT to use", "## When to use subagents"):
            with self.subTest(head):
                self.assertEqual([], self.rules(body=f"{head}\n- text\n"))

    def test_a_heading_inside_a_code_block_is_not_a_heading(self):
        self.assertEqual([], self.rules(body="```markdown\n## When to use\n## Changelog\n```\n"))

    def test_bookkeeping_does_not_belong_in_the_instructions(self):
        for head in ("Changelog", "Version history", "License", "Credits"):
            with self.subTest(head):
                self.assertEqual(["bookkeeping-in-body"], self.rules(body=f"## {head}\n- text\n"))

    def test_install_steps_can_be_part_of_the_job(self):
        self.assertEqual([], self.rules(body="## Install\n`npm i`\n"))

    def test_a_body_that_is_mostly_code(self):
        code = "```python\n" + "print('a fairly long line of code here')\n" * 300 + "```\n"
        self.assertEqual(["mostly-code"], self.rules(body="Run this.\n\n" + code))
        self.assertEqual([], self.rules(body="Run this.\n\n```python\nprint(1)\n```\n"))

    def test_the_same_paragraph_twice(self):
        self.assertEqual(["repeated-text"], self.rules(body=f"{PARA}\n\nOther.\n\n{PARA}\n"))


class TheOtherFiles(SkillCase):
    def test_text_repeated_in_a_file_the_skill_reads(self):
        r = self.run_on(body=f"{PARA}\n\nSee references/a.md", files={"references/a.md": f"# A\n\n{PARA}\n"})
        self.assertEqual([("repeated-text", "references/a.md")], [(f.rule, f.file) for f in r.findings])

    def test_a_file_only_reached_through_another(self):
        files = {"references/a.md": "See [b](b.md).", "references/b.md": "Text."}
        self.assertEqual(["reached-through-another-file"], self.rules(body="See references/a.md", files=files))
        self.assertEqual([], self.rules(body="See references/a.md and `b.md`", files=files))

    def test_pointing_at_the_folder_counts_as_pointing_at_its_files(self):
        files = {"references/a.md": "See b.md.", "references/b.md": "Text."}
        for body in ("Read the matching file in `references/`.", "Read references/<topic>.md"):
            with self.subTest(body):
                self.assertEqual([], self.rules(body=body, files=files))

    def test_windows_paths_point_at_files_too(self):
        r = self.run_on(body=r"Read C:\Users\me\skills\notes\a\guide.md",
                        files={"a/guide.md": "a" * 400, "b/guide.md": "b" * 4000})
        self.assertEqual(100, r.metrics["tokens_if_all_read"] - r.metrics["tokens_each_use"])

    def test_one_finding_however_many_files(self):
        files = {"references/a.md": " ".join(f"f{i}.md" for i in range(9)),
                 **{f"references/f{i}.md": LONG for i in range(9)}}
        self.assertEqual(["no-contents-list", "reached-through-another-file"],
                         sorted(self.rules(body="See references/a.md", files=files)))

    def test_a_long_file_needs_a_contents_list(self):
        body = "See references/a.md"
        self.assertEqual(["no-contents-list"], self.rules(body=body, files={"references/a.md": LONG}))
        self.assertEqual([], self.rules(body=body, files={"references/a.md": TOC + LONG}))

    def test_files_claude_is_never_sent_to_cost_nothing(self):
        files = {"README.md": LONG + PARA, "LICENSE.md": LONG, "notes/x.md": LONG,
                 "inner/SKILL.md": f"{PARA}\n\n{LONG}", "inner/deep.md": LONG}
        self.assertEqual([], self.rules(body=f"{PARA}\n\nSee README.md, LICENSE.md and inner/deep.md", files=files))

    def test_a_link_out_of_the_skill_is_not_read(self):
        outside = self.root / "outside.md"
        outside.write_text(f"{PARA}\n\n{LONG}", encoding="utf-8")
        self.skill(files={"references/a.md": "x"})
        try:
            (self.root / "notes" / "references" / "out.md").symlink_to(outside)
        except OSError:
            self.skipTest("this account can't make links")
        self.assertEqual([], self.rules(body=f"{PARA}\n\nSee references/out.md"))


class AHostileFile(SkillCase):
    """A downloaded skill is checked before anyone trusts it, so no text in it may stall the check."""

    def test_no_text_makes_the_check_slow(self):
        n = 30_000
        for name, body in {"fences that never close": "```a\n" * n, "one endless word": "a" * n * 4,
                           "one endless path": "a/" * n * 2, "blank lines": "x" + "\n" * n * 2 + "x",
                           "heading of hashes": "# " + "# " * n + "x", "indented blanks": " \n" * n + "x",
                           "the same paragraph": f"{PARA}\n\n" * 5000}.items():
            for where in ("body", "file"):
                with self.subTest(name, where=where):
                    kw = {"body": body} if where == "body" else {"body": "See a.md", "files": {"a.md": body}}
                    skill = self.skill(**kw)
                    start = time.perf_counter()
                    self.assertEqual("ok", BuiltinEfficiency().execute(skill, Context(out_dir=self.root)).status)
                    self.assertLess(time.perf_counter() - start, 1.5)


class TheThreeCosts(SkillCase):
    def test_every_chat_each_use_and_everything_read(self):
        r = self.run_on(body="b" * 400 + " references/a.md",
                        files={"references/a.md": "a" * 800, "other.md": "o" * 900})
        m = r.metrics
        self.assertEqual(round((len("notes") + len(DESC)) / 4), m["tokens_every_chat"])
        self.assertAlmostEqual(104, m["tokens_each_use"], delta=2)
        self.assertEqual(m["tokens_each_use"] + 200, m["tokens_if_all_read"])

    def test_what_is_cut_off_is_not_counted(self):
        self.assertLessEqual(self.run_on(desc="d" * 4000).metrics["tokens_every_chat"], 386)


if __name__ == "__main__":
    unittest.main()
