"""Text from the sealed box is untrusted, and JSON can carry half of a two-part character ("\\ud800"). Python keeps it,
then fails when the text is written out as UTF-8: a paid run was lost as "It stopped unexpectedly", or every later
reply about that skill was silently dropped. So each box file is read through one parser that makes its text valid."""
from __future__ import annotations

import ast
import json
import threading
import unittest
from pathlib import Path

from skillcheck import plugin_eval
from skillcheck.sandbox import box, box_text
from skillcheck.service import answers
from test_plugin_eval import TASKS, practice, results
from test_trials_tools import FakeBox, ToolTest

PACKAGE = Path(box.__file__).resolve().parent.parent
HALF = "\\ud800"                       # as it appears in the file: a JSON escape for half a character


def writes(value: object) -> bool:
    try:
        json.dumps(value, ensure_ascii=False).encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


class JsonTextTest(unittest.TestCase):
    def test_every_string_comes_out_valid_and_whole_characters_are_kept(self):
        raw = f'{{"a{HALF}": ["x{HALF}y", {{"b": "{HALF}"}}], "ok": "\\ud83d\\ude00", "n": 3}}'.encode()
        self.assertFalse(writes(json.loads(raw)), "the plain parser keeps the half character")
        data = box_text.json_text(raw)
        self.assertTrue(writes(data))
        self.assertEqual(data["ok"], "\U0001F600")
        self.assertEqual(data["a?"], ["x?y", {"b": "?"}])
        self.assertEqual(data["n"], 3)
        self.assertEqual(box_text.json_text(f'"{HALF}"'.encode()), "?")

    def test_deep_nesting_that_the_parser_accepts_is_cleaned_without_recursing(self):
        depth = 500
        data = box_text.json_text(("[" * depth + f'"{HALF}"' + "]" * depth).encode())
        for _ in range(depth):
            data = data[0]
        self.assertEqual(data, "?")


class EveryBoxFileGoesThroughItTest(unittest.TestCase):
    """The engine's readers of box files, found by walking every module's AST: none parses one itself."""

    def test_no_engine_module_parses_a_box_file_with_plain_json(self):
        offenders = []
        for path in sorted(PACKAGE.rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and ast.unparse(node.func) == "json.loads" and \
                        any(".files" in ast.unparse(a) for a in node.args):
                    offenders.append(f"{path.relative_to(PACKAGE.parent)}:{node.lineno}")
        self.assertEqual(offenders, [])

    def test_the_walk_catches_one(self):
        tree = ast.parse("json.loads(result.files['results.json'])")
        self.assertTrue(any(isinstance(n, ast.Call) and ".files" in ast.unparse(n.args[0])
                            for n in ast.walk(tree) if isinstance(n, ast.Call) and n.args))


class StoredRunTest(ToolTest):
    """End to end on the Claude Code path: the judge's excerpt and the whole answer both reach the store writable."""

    def test_a_half_character_in_any_answer_still_stores_and_sends(self):
        report = json.dumps(results(("11", "11"), ("11", "11"))).replace("the answer", f"the {HALF} answer")
        long_whole = "x" * 7000 + HALF
        fake = self.use(FakeBox({"results.json": report.encode(),
                                 "answers.json": (f'{{"t01": {{"with": {{"text": "{long_whole}"}}, '
                                                  f'"without": {{"text": "{HALF}"}}}}}}').encode()}))
        fake.rehearsal = {"files": {"results.json": practice()}}
        out = plugin_eval.score(self.folder, "my-skill", TASKS, key="sk", model="claude-sonnet-5-5", limit_usd=2.0,
                                cancel=threading.Event(), step=self.steps.append)
        kept, rows = answers.split("tr_1", out)
        self.assertTrue(rows, "the long answer is kept whole in its own row")
        self.assertTrue(writes(kept) and writes(rows))
        self.assertEqual(out["tasks"][1]["with"]["answer"], "the ? answer")


if __name__ == "__main__":
    unittest.main()
