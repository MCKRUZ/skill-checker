"""Improve must fix real problems, not grow a skill to fit a checker's template, and must keep its settings.

On 2026-12-30 improving real skills added Purpose, Prerequisites, Troubleshooting and Limitations sections, because each
checker remark about a missing section was handed over as a fault. It also moved `user-invocable: false` under
`metadata`, where Claude Code doesn't read it, because the open spec doesn't list that field."""
from __future__ import annotations

import unittest
from pathlib import Path

from skillcheck import skill_settings
from skillcheck.service.briefs import improve_brief
from tests.test_make_improve import BriefTest, MakeImproveTest, ScriptedMaker

report = BriefTest.report


def finding(rule: str, title: str, severity: str = "medium", **more) -> dict:
    return {"rule": rule, "title": title, "severity": severity, **more}


# One of each remark that asks for a section, a tag or a layout, worded as the checkers word it.
TEMPLATE = [
    finding("SCHEMA:body_recommended_section", "Missing recommended section: '## Instructions'"),
    finding("QUALITY:quality_correctness", "SKILL_SPEC recommended field missing: 'metadata.tags'"),
    finding("QUALITY:quality_correctness", "No examples provided", "low"),
    finding("QUALITY:quality_discoverability", "No '## Purpose' section", "low"),
    finding("QUALITY:quality_reliability", "No limitations documented", "low"),
    finding("QUALITY:quality_reliability", "No prerequisites/requirements documented", "low"),
    finding("QUALITY:quality_reliability", "No troubleshooting section documented", "low"),
    finding("QUALITY:quality_reliability", "No mention of error handling or validation", "low"),
    finding("SCHEMA:author_missing", "Author not specified in metadata", "low"),
    finding("SCHEMA:folder_hierarchy", "Skill not in standard location (skills/ or team-skills/)"),
    finding("SCHEMA:unexpected_file", "Unexpected 'BACKLOG.md' in skill root", "low"),
    finding("RUBRIC_EVAL:rubric_example_quality", "[6/10] Examples are helpful, relevant, show proper usage"),
    finding("RUBRIC_EVAL:rubric_error_handling_quality", "[6/10] Are the documented error scenarios realistic"),
    finding("RUBRIC_EVAL:rubric_workflow_completeness", "[6/10] Do the instructions cover a complete workflow?"),
    finding("RUBRIC_EVAL:rubric_overall", "Rubric evaluation failed: criteria below 7/10: example_quality", "high"),
    finding("no-examples", "No examples", "low"),
]
SPEC_ONLY = [
    finding("spec", "Unexpected fields in frontmatter: user-invocable. Only ['allowed-tools', 'name'] are allowed."),
    finding("SCHEMA:unknown_field", "Frontmatter field(s) outside the agentskills.io spec: user-invocable, "
                                    "argument-hint; agents may ignore them", "low"),
    finding("HARNESS:HM-DMI-IGNORED", "hermes: disable-model-invocation is ignored: the model still sees it", "low"),
]
REAL = [
    finding("PII:personal_paths", "Personal Windows user path: C:\\Users\\someone", "high"),
    finding("description-has-no-'when-to-use'-trigger", "Description has no 'when to use' trigger"),
    finding("SCHEMA:yaml_syntax", "Invalid YAML syntax in frontmatter: mapping values are not allowed", "high"),
    finding("RUBRIC_EVAL:rubric_instruction_clarity", "[6/10] Instructions are easy to follow"),
    finding("QUALITY:quality_efficiency", "Instructions lack clear action verbs"),
    finding("spec", "Unexpected fields in frontmatter: user-invocable, autor. Only ['name'] are allowed."),
]


class PaddingBriefTest(unittest.TestCase):
    def test_remarks_that_only_ask_for_a_template_never_reach_the_improver(self):
        for f in TEMPLATE + SPEC_ONLY:
            with self.subTest(f["title"]):
                self.assertNotIn(f["title"], improve_brief("x", report(f)))

    def test_real_problems_still_reach_the_improver(self):
        for f in REAL:
            with self.subTest(f["title"]):
                self.assertIn(f["title"], improve_brief("x", report(f)))

    def test_the_improver_is_not_told_to_add_tags_and_is_told_not_to_pad(self):
        brief = improve_brief("x", report())
        self.assertNotIn("missing tags", brief)
        self.assertIn("Never add a section", brief)
        self.assertIn("a placeholder", brief)

    def test_the_improver_may_leave_the_skill_unchanged(self):
        self.assertIn("change nothing", improve_brief("x", report()))


class SettingsTest(unittest.TestCase):
    def test_a_setting_moved_dropped_added_or_changed_is_caught(self):
        before = {"name": "x", "user-invocable": False}
        for after in ({"name": "x", "metadata": {"user-invocable": "false"}}, {"name": "x"},
                      {"name": "x", "user-invocable": True},
                      {"name": "x", "user-invocable": False, "disable-model-invocation": True}):
            with self.subTest(after):
                self.assertTrue(skill_settings.changed(before, after))

    def test_the_same_tools_written_another_way_are_the_same(self):
        for text in ("Read, Bash(git add *)", "Read Bash(git add *)", "Bash(git add *) Read"):
            self.assertEqual(skill_settings.changed({"allowed-tools": ["Read", "Bash(git add *)"]},
                                                    {"allowed-tools": text}), [])
        self.assertEqual(skill_settings.changed({"allowed-tools": "Read"}, {"allowed-tools": "Read Bash"}),
                         ["allowed-tools"])

    def test_other_fields_may_change(self):
        self.assertEqual(skill_settings.changed({"description": "a", "when_to_use": "b"}, {"description": "c"}), [])


class SettingsGuardTest(unittest.TestCase):
    """A real improve run: a version that lost a setting is thrown away, and the skill stays as it was."""

    setUp, job = MakeImproveTest.setUp, MakeImproveTest.job

    def improve_from(self, before: str, after: str) -> dict:
        maker = ScriptedMaker("mover", lambda folder: (folder / "SKILL.md").write_text(after, encoding="utf-8"))
        self.service.improver._makers = lambda: [maker]
        src = self.tmp / "src2" / "quiet"
        src.mkdir(parents=True)
        (src / "SKILL.md").write_text(before, encoding="utf-8")
        skill = self.service.workspace.import_source(str(src))[0]
        version = self.service.workspace.latest_version(skill["id"])
        self.service.checks.run(self.job(), version["id"])
        return self.service.improver.improve(self.job(), version["id"], "mover", "")

    HEAD = "---\nname: quiet\ndescription: Use when asked to be quiet.\n"

    def test_a_version_that_lost_a_setting_is_discarded(self):
        row = self.improve_from(self.HEAD + "user-invocable: false\n---\nBe quiet.\n",
                                self.HEAD + "metadata:\n  user-invocable: \"false\"\n---\nBe quiet.\n")
        self.assertEqual(row["status"], "error")
        self.assertIn("user-invocable", row["error"])
        self.assertIsNone(row["to_version_id"])

    def test_a_version_that_kept_its_settings_is_kept(self):
        row = self.improve_from(self.HEAD + "user-invocable: false\n---\nBe quiet.\n",
                                self.HEAD + "user-invocable: false\n---\nStay quiet.\n")
        self.assertEqual(row["status"], "done")


del MakeImproveTest, BriefTest      # or unittest would run their cases here too

if __name__ == "__main__":
    unittest.main()
