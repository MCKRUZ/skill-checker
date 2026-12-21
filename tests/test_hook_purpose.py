"""Why a hook is there: the opening note of the script it runs, read from the script itself, and the folder family the
script belongs to. Reads files in a temp folder only."""
import tempfile
import unittest
from pathlib import Path

from skillcheck import hook_purpose
from skillcheck.hook_purpose import LOOSE, Reader, family, note_in, short
from skillcheck.runner import remove_tree


class NoteTest(unittest.TestCase):
    def test_hash_comments_after_a_shebang(self):
        text = "#!/usr/bin/env bash\n# Auto-format files Claude edits.\n# Only in repos that adopted it.\n\nset -e\n"
        self.assertEqual(note_in(text), "Auto-format files Claude edits. Only in repos that adopted it.")

    def test_a_python_docstring_whose_quotes_stand_alone_on_their_line(self):
        text = ('#!/usr/bin/env python3\n"""\nSpend guard: stops a session that runs past its budget.\n\n'
                'Details nobody needs in the list.\n"""\nimport sys\n')
        self.assertEqual(note_in(text), "Spend guard: stops a session that runs past its budget.")

    def test_a_one_line_python_docstring(self):
        text = '"""PostToolUse hook: non-blocking semgrep security scanning."""\nimport os\n'
        self.assertEqual(note_in(text), "PostToolUse hook: non-blocking semgrep security scanning.")

    def test_a_block_comment_with_stars_stops_at_its_tags(self):
        text = ("/**\n * Forwards a Claude Code hook event to the Jarvis HUD.\n * @param event the event\n */\n"
                "import fs;\n")
        self.assertEqual(note_in(text), "Forwards a Claude Code hook event to the Jarvis HUD.")

    def test_line_comments_after_strict_mode_and_type_check_lines(self):
        text = "// @ts-check\n'use strict';\n// Logs when each prompt was sent.\nconst x = 1;\n"
        self.assertEqual(note_in(text), "Logs when each prompt was sent.")

    def test_a_powershell_help_block_keeps_the_text_under_its_keywords(self):
        text = ("#Requires -Version 7\n<#\n.SYNOPSIS\n    Git Safety Hook - Block dangerous git patterns.\n"
                ".DESCRIPTION\n    Long story.\n#>\nparam()\n")
        self.assertEqual(note_in(text), "Git Safety Hook - Block dangerous git patterns.")

    def test_banner_copyright_and_licence_lines_are_not_the_note(self):
        text = ("# ==========\n# Copyright 2026 Someone\n# SPDX-License-Identifier: MIT\n# ==========\n"
                "# Block Find Hook: blocks the find command.\n")
        self.assertEqual(note_in(text), "Block Find Hook: blocks the find command.")

    def test_a_bare_title_takes_the_paragraph_after_it(self):
        text = "# Spend guard\n#\n# Stops a session that runs past its budget.\n"
        self.assertEqual(note_in(text), "Spend guard: Stops a session that runs past its budget.")

    def test_a_heading_without_a_full_stop_takes_the_paragraph_under_it(self):
        text = "# Langfuse Hook for Claude Code\n#\n# Sends each session's trace to Langfuse.\n"
        self.assertEqual(note_in(text), "Langfuse Hook for Claude Code: Sends each session's trace to Langfuse.")

    def test_the_scripts_own_file_name_is_not_part_of_the_note(self):
        text = '"""spec_gate.py — PreToolUse gate.\n\nRefuses edits to code that has no spec yet.\n"""\n'
        self.assertEqual(note_in(text, "spec_gate.py"), "PreToolUse gate. Refuses edits to code that has no spec yet.")

    def test_dated_change_history_ends_the_note(self):
        text = ("# SessionStart Hook - Inject previous context into new session\n"
                "# Rewrote 2026-02-17: Previously only printed status messages.\n# Updated 2026-03-23: Nexus sync.\n")
        self.assertEqual(note_in(text), "SessionStart Hook - Inject previous context into new session")

    def test_code_before_any_comment_means_no_note(self):
        self.assertEqual(note_in("import fs from 'fs';\n// a later comment\n"), "")

    def test_a_built_bundle_gives_no_note(self):
        self.assertEqual(note_in('"use strict";\nvar __create = Object.create;\n'), "")

    def test_batch_file_remarks(self):
        self.assertEqual(note_in("@echo off\nREM Clears the temp folder.\n"), "Clears the temp folder.")

    def test_a_long_note_is_cut_at_a_sentence_end(self):
        sentence = "This sentence explains one more thing the hook does for you today. "
        out = short(sentence * 8)
        self.assertLessEqual(len(out), hook_purpose.MAX_CHARS)
        self.assertTrue(out.endswith("today."))

    def test_a_long_note_without_sentences_is_cut_at_a_word(self):
        out = short("word " * 100)
        self.assertLessEqual(len(out), hook_purpose.MAX_CHARS + 1)
        self.assertTrue(out.endswith("word…"))


class FamilyTest(unittest.TestCase):
    home = Path("/home/matt")
    hooks = home / ".claude" / "hooks"

    def test_a_script_in_a_hooks_subfolder_belongs_to_that_subfolder(self):
        self.assertEqual(family(self.hooks / "quality-gates" / "git-safety.ps1", self.home), "quality-gates")
        self.assertEqual(family(self.hooks / "spend-guard" / "lib" / "x.py", self.home), "spend-guard")

    def test_a_script_loose_in_the_hooks_folder_has_its_own_band(self):
        self.assertEqual(family(self.hooks / "jarvis-hud-forward.mjs", self.home), LOOSE)

    def test_generic_folder_names_give_way_to_the_project_above_them(self):
        nexus = self.home / "Code Repos" / "Nexus"
        self.assertEqual(family(nexus / "hooks" / "nexus-user-prompt-submit.mjs", self.home), "Nexus")
        self.assertEqual(family(nexus / "packages" / "cli" / "dist" / "index.js", self.home), "Nexus")
        self.assertEqual(family(nexus / ".claude" / "hooks" / "fmt.sh", self.home), "Nexus")


class ReaderTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-purpose-"))
        self.addCleanup(remove_tree, self.tmp)

    def test_each_script_is_read_once_per_reader(self):
        script = self.tmp / "guard.py"
        script.write_text('"""Blocks risky pushes."""\n', encoding="utf-8")
        reader = Reader()
        self.assertEqual(reader.note(script), "Blocks risky pushes.")
        script.write_text('"""Something else."""\n', encoding="utf-8")
        self.assertEqual(reader.note(script), "Blocks risky pushes.", "one listing reads a script once")
        self.assertEqual(Reader().note(script), "Something else.", "the next listing reads it again")

    def test_only_the_start_of_a_script_is_read(self):
        script = self.tmp / "late.sh"
        script.write_text("\n" * (hook_purpose.READ_BYTES + 10) + "# A note too far down.\n", encoding="utf-8")
        self.assertEqual(Reader().note(script), "")

    def test_a_missing_script_or_a_folder_has_no_note(self):
        self.assertEqual(Reader().note(self.tmp / "gone.py"), "")
        self.assertEqual(Reader().note(self.tmp), "")

    def test_a_byte_order_mark_does_not_hide_the_note(self):
        script = self.tmp / "bom.ps1"
        script.write_bytes("\ufeff# Saves what each tool did.\n".encode("utf-8"))
        self.assertEqual(Reader().note(script), "Saves what each tool did.")


if __name__ == "__main__":
    unittest.main()
