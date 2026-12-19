"""The desktop app has no console, so on Windows every child process the engine starts would open its own
console window unless it passes creationflags=NO_WINDOW. This walks the engine's source (not a grep: the AST of
every module) and fails on any subprocess call that does not pass creationflags."""
from __future__ import annotations

import ast
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent / "skillcheck"
# Runs only inside the sealed box, a Linux container: it has no windows, and its children die with it.
IN_THE_BOX = PACKAGE / "sandbox" / "entry.py"
SPAWNERS = {"run", "call", "check_call", "check_output", "Popen"}


def _spawn_calls_without_flags(tree: ast.AST) -> list[int]:
    bad = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        owner = node.func.value
        if isinstance(owner, ast.Name) and owner.id == "subprocess" and node.func.attr in SPAWNERS:
            if not any(k.arg == "creationflags" for k in node.keywords):
                bad.append(node.lineno)
    return bad


class NoConsoleWindowsTest(unittest.TestCase):
    def test_every_subprocess_call_hides_its_window(self):
        offenders = []
        modules = sorted(set(PACKAGE.rglob("*.py")) - {IN_THE_BOX})
        self.assertGreater(len(modules), 10)
        for path in modules:
            for line in _spawn_calls_without_flags(ast.parse(path.read_text(encoding="utf-8"))):
                offenders.append(f"{path.relative_to(PACKAGE.parent)}:{line}")
        self.assertEqual(offenders, [], "subprocess calls that would open a console window")

    def test_checker_catches_a_bare_call(self):
        self.assertEqual(_spawn_calls_without_flags(ast.parse("import subprocess\nsubprocess.run(['x'])")), [2])


if __name__ == "__main__":
    unittest.main()
