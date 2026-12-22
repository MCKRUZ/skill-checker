"""Three slips that keep a hook from working, found from its settings alone: a matcher written like a permission
rule (it never matches a tool's name), a variable Claude Code never sets, and a timeout written in milliseconds.
The hook entries below are the shapes found in real settings files on 2026-12-21."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from skillcheck import hook_slips  # noqa: E402

FORMAT_CS = {"type": "command", "command": "dotnet format --include \"$CLAUDE_FILE_PATH\" --verbosity quiet",
             "timeout": 15000}
PRETTIER = {"type": "command", "command": "npx prettier --write \"$CLAUDE_FILE_PATH\"", "timeout": 10000}
PUSH_PROMPT = {"type": "prompt", "prompt": "Before pushing, list the commits that will be pushed."}


def codes(event: str, matcher: str, hook: dict) -> list[str]:
    return [s["code"] for s in hook_slips.slips(event, matcher, hook)]


class MatcherRuleTest(unittest.TestCase):
    def test_a_matcher_written_like_a_permission_rule_is_found(self) -> None:
        for matcher in ("Write(*.cs)", "Write(*.tsx)", "Bash(git push*)", " Edit(src/**) "):
            self.assertIn("matcher_rule", codes("PostToolUse", matcher, FORMAT_CS), matcher)
        self.assertEqual(codes("PreToolUse", "Bash(git push*)", PUSH_PROMPT), ["matcher_rule"])

    def test_the_finding_says_the_hook_never_runs_and_names_the_rule(self) -> None:
        [slip] = [s for s in hook_slips.slips("PreToolUse", "Bash(git push*)", PUSH_PROMPT)]
        self.assertIn("Bash(git push*)", slip["text"])
        self.assertIn("never runs", slip["text"])

    def test_real_regular_expressions_and_plain_names_are_not_found(self) -> None:
        for matcher in ("^(Bash|PowerShell|Read|Grep|mcp__plugin_x__ctx_.*)$", "^Edit$", "Edit|Write", "Edit, Write",
                        "mcp__memory__.*", "Notebook(Edit|Read)", "", "*", "Bash"):
            self.assertNotIn("matcher_rule", codes("PostToolUse", matcher, PRETTIER), matcher)

    def test_only_tool_events_are_judged(self) -> None:
        self.assertNotIn("matcher_rule", codes("SessionStart", "Write(*.cs)", FORMAT_CS))
        for event in hook_slips.TOOL_EVENTS:
            self.assertIn("matcher_rule", codes(event, "Write(*.cs)", FORMAT_CS), event)


class UnsetVariableTest(unittest.TestCase):
    def test_a_variable_claude_code_never_sets_is_found_in_every_spelling(self) -> None:
        for command in ("prettier --write \"$CLAUDE_FILE_PATH\"", "x ${CLAUDE_FILE_PATH}", "x %CLAUDE_FILE_PATH%",
                        "x $env:CLAUDE_FILE_PATH", "x $CLAUDE_FILE_PATHS", "echo $CLAUDE_TOOL_INPUT",
                        "echo $CLAUDE_TOOL_NAME", "echo $CLAUDE_TOOL_OUTPUT"):
            self.assertEqual(codes("PostToolUse", "Edit", {"type": "command", "command": command}),
                             ["unset_variable"], command)

    def test_it_is_found_in_a_hook_that_lists_its_arguments_apart(self) -> None:
        hook = {"type": "command", "command": "npx", "args": ["prettier", "--write", "${CLAUDE_FILE_PATH}"]}
        self.assertEqual(codes("PostToolUse", "Edit", hook), ["unset_variable"])

    def test_the_finding_names_the_variable_and_where_the_path_really_is(self) -> None:
        [slip] = hook_slips.slips("PostToolUse", "Edit", {"type": "command", "command": "x \"$CLAUDE_FILE_PATH\""})
        self.assertIn("CLAUDE_FILE_PATH", slip["text"])
        self.assertIn("tool_input.file_path", slip["text"])

    def test_the_variables_claude_code_does_set_are_never_found(self) -> None:
        for name in hook_slips.DOCUMENTED_VARIABLES:
            hook = {"type": "command", "command": f"node \"${{{name}}}/x.js\" $" + name}
            self.assertEqual(codes("PostToolUse", "Edit", hook), [], name)

    def test_a_longer_name_that_starts_the_same_is_not_found(self) -> None:
        self.assertEqual(codes("PostToolUse", "Edit", {"type": "command", "command": "x $CLAUDE_TOOL_NAMES_OK"}), [])

    def test_prompt_hooks_are_not_judged(self) -> None:
        hook = {"type": "prompt", "prompt": "Look at $CLAUDE_FILE_PATH"}
        self.assertEqual(codes("PostToolUse", "Edit", hook), [])


class MillisecondTimeoutTest(unittest.TestCase):
    def test_a_timeout_of_a_thousand_or_more_is_found_with_what_it_was_meant_to_be(self) -> None:
        [slip] = hook_slips.slips("Stop", "", {"type": "command", "command": "dotnet build", "timeout": 60000})
        self.assertEqual(slip["code"], "ms_timeout")
        self.assertIn("60000", slip["text"])
        self.assertIn("60 seconds", slip["text"])
        self.assertIn("16 hours", slip["text"])

    def test_timeouts_in_seconds_and_odd_values_are_not_found(self) -> None:
        for timeout in (30, 600, 999, None, True, "60000", 12.5):
            hook = {"type": "command", "command": "x", "timeout": timeout}
            self.assertEqual(codes("Stop", "", hook), [], timeout)

    def test_meant_seconds_round_and_never_reach_zero(self) -> None:
        self.assertEqual(hook_slips.meant_seconds(15000), 15)
        self.assertEqual(hook_slips.meant_seconds(1499), 1)
        self.assertEqual(hook_slips.meant_seconds(2500), 3)


class TogetherTest(unittest.TestCase):
    def test_the_real_csharp_format_hook_had_all_three(self) -> None:
        self.assertEqual(codes("PostToolUse", "Write(*.cs)", FORMAT_CS),
                         ["matcher_rule", "unset_variable", "ms_timeout"])

    def test_a_working_hook_has_none(self) -> None:
        hook = {"type": "command", "command": "pwsh", "args": ["-File", "${CLAUDE_PROJECT_DIR}/fmt.ps1"],
                "timeout": 30}
        self.assertEqual(codes("PostToolUse", "Edit|Write|MultiEdit", hook), [])


if __name__ == "__main__":
    unittest.main()
