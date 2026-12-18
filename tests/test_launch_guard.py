"""A Python tool's .exe launcher must never be started: Avast's sandbox scan can get stuck on one, and on this machine
that froze Windows (harbor.exe twice on 2026-12-18). Everything skillcheck starts, and everything those tools start in
turn, must run a launcher's script through its python instead.

The stand-in launchers here are bare zip files named .exe. Windows can't start them, so a test that gets past the
guard fails with a start error and never runs a real launcher."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from skillcheck import launch_guard, runner

ECHO = "import sys\nprint('ran', '|'.join(sys.argv[1:]))\nsys.exit(5)\n"


def standin(folder: Path, name: str, script: str = ECHO, python: str = sys.executable) -> Path:
    path = folder / f"{name}.exe"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("__main__.py", f"#!{python}\n# -*- coding: utf-8 -*-\n{script}")
    return path


@unittest.skipUnless(os.name == "nt", "launchers are a Windows thing")
class LaunchGuardTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="guard test "))   # a space, as in "Code Repos"

    def guarded(self, code: str, env: dict | None = None) -> subprocess.CompletedProcess:
        """Run `code` the way skillcheck runs a tool: as an entry point behind the guard."""
        (self.dir / "faketool.py").write_text("def main():\n" + "".join(f"    {line}\n" for line in code.splitlines()),
                                              encoding="utf-8")
        return subprocess.run([sys.executable, "-c", runner._bootstrap("faketool", "main"), "faketool"],
                              capture_output=True, text=True, timeout=60, creationflags=runner.NO_WINDOW,
                              env={**os.environ, "PYTHONPATH": str(self.dir), **(env or {})})

    def test_only_launchers_are_redirected(self):
        launcher = standin(self.dir, "standin")
        cmd = launch_guard.redirect([str(launcher), "run", "a b"])
        self.assertEqual(sys.executable, cmd[0])
        self.assertEqual([str(launcher), "run", "a b"], cmd[-3:])
        for other in ([sys.executable, "-V"], ["git", "status"], [str(self.dir / "missing.exe")], []):
            self.assertEqual(other, launch_guard.redirect(other))

    def test_a_tool_that_starts_a_launcher_by_path_gets_its_python_instead(self):
        # As SkillEvaluator starts harbor: full path, own process group, an environment of its own.
        launcher = standin(self.dir, "standin")
        p = self.guarded("import os, subprocess\n"
                         f"p = subprocess.Popen([{str(launcher)!r}, 'run', '--job-name', 'a b'], env=dict(os.environ),\n"
                         "    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,\n"
                         "    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)\n"
                         "print(p.communicate()[0].decode().strip(), p.returncode)")
        self.assertEqual("ran run|--job-name|a b 5", p.stdout.strip(), p.stderr)

    def test_a_launcher_found_by_name_is_redirected(self):
        standin(self.dir, "standin")
        p = self.guarded("import subprocess\nprint(subprocess.run(['standin', 'x'], capture_output=True, text=True).stdout)",
                         {"PATH": str(self.dir) + os.pathsep + os.environ["PATH"]})
        self.assertEqual("ran x", p.stdout.strip(), p.stderr)

    def test_a_launcher_started_through_asyncio_is_redirected(self):
        # Harbor starts its own programs this way.
        launcher = standin(self.dir, "standin")
        p = self.guarded("import asyncio\nasync def go():\n"
                         f"    p = await asyncio.create_subprocess_exec({str(launcher)!r}, 'x', stdout=asyncio.subprocess.PIPE)\n"
                         "    return (await p.communicate())[0].decode()\nprint(asyncio.run(go()))")
        self.assertEqual("ran x", p.stdout.strip(), p.stderr)

    def test_the_guard_follows_into_what_a_launcher_starts(self):
        inner = standin(self.dir, "inner")
        outer = standin(self.dir, "outer", f"import subprocess\nsubprocess.run([{str(inner)!r}, 'deep'])\n")
        p = self.guarded(f"import subprocess\nsubprocess.run([{str(outer)!r}])")
        self.assertEqual("ran deep", p.stdout.strip(), p.stderr)

    def test_a_launcher_that_cannot_be_redirected_is_refused_not_started(self):
        launcher = standin(self.dir, "standin")
        orphan = standin(self.dir, "orphan", python=r"C:\nowhere\python.exe")
        quoted = f'"{launcher}" x'
        for start in (f"subprocess.run([{str(orphan)!r}])", f"subprocess.run({quoted!r})",
                      f"subprocess.run({quoted!r}, shell=True)", f"os.system({quoted!r})",
                      f"os.startfile({str(launcher)!r})", f"os.spawnv(os.P_WAIT, {str(launcher)!r}, ['x'])",
                      f"subprocess.run(['x'], executable={str(launcher)!r})"):
            p = self.guarded("import os, subprocess\ntry:\n"
                             f"    {start}\n    print('started')\nexcept OSError as e:\n    print(e)")
            self.assertIn("skillcheck refused to start", p.stdout, f"{start}: {p.stderr}")

    def test_ordinary_programs_still_start(self):
        p = self.guarded("import os, subprocess, sys\n"
                         "print(subprocess.run([sys.executable, '-c', 'print(1)'], capture_output=True, text=True).stdout.strip())\n"
                         "print(subprocess.run('echo 2', shell=True, capture_output=True, text=True).stdout.strip())")
        self.assertEqual("1\n2", p.stdout.strip(), p.stderr)

    def test_a_redirected_tool_does_not_import_from_the_folder_it_runs_in(self):
        # A launcher never does, and the folder can be a skill someone else wrote.
        launcher = standin(self.dir, "standin", "import json\nprint('real' if hasattr(json, 'loads') else 'planted')\n")
        planted = Path(tempfile.mkdtemp())
        (planted / "json.py").write_text("", encoding="utf-8")
        p = subprocess.run(launch_guard.redirect([str(launcher)]), cwd=planted, capture_output=True, text=True,
                           timeout=60, creationflags=runner.NO_WINDOW)
        self.assertEqual("real", p.stdout.strip(), p.stderr)

    def test_skillcheck_itself_never_starts_a_launcher(self):
        launcher = standin(self.dir, "standin")
        for start in (runner.run, runner.stream):
            res = start([str(launcher), "x"], timeout=60)
            self.assertEqual((5, "ran x"), (res.rc, res.stdout.strip()), res.stderr)

    def test_a_tool_reached_through_a_shim_is_guarded_too(self):
        launcher = standin(self.dir, "standin")
        (self.dir / "faketool.py").write_text(
            f"import subprocess\ndef main():\n    subprocess.run([{str(launcher)!r}, 'x'])\n", encoding="utf-8")
        shims = Path(tempfile.mkdtemp())
        runner.write_shims(shims, {"fakecli": (sys.executable, "faketool", "main")})
        with mock.patch.dict(os.environ, {"PYTHONPATH": str(self.dir)}):
            p = subprocess.run([str(shims / "fakecli.cmd")], capture_output=True, text=True, timeout=60,
                               creationflags=runner.NO_WINDOW)
        self.assertEqual("ran x", p.stdout.strip(), p.stderr)


if __name__ == "__main__":
    unittest.main()
