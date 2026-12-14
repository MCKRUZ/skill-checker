"""On Windows, uv puts each tool behind a small unsigned .exe launcher. Antivirus can hold those launchers at
process start indefinitely (observed: Avast, thread stuck 'Initialized'), while the tool's own python.exe runs
fine. So the engine runs uv tools through their environment's interpreter instead of the launcher."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skillcheck import runner


def fake_tool_env(tools_dir: Path, package: str, script: str, target: str) -> Path:
    env = tools_dir / package
    dist = env / "Lib" / "site-packages" / f"{package.replace('-', '_')}-1.0.dist-info"
    dist.mkdir(parents=True)
    (dist / "entry_points.txt").write_text(f"[console_scripts]\n{script} = {target}\n", encoding="utf-8")
    scripts = env / "Scripts"
    scripts.mkdir()
    (scripts / "python.exe").write_bytes(b"")
    return env


class LauncherResolutionTest(unittest.TestCase):
    def setUp(self):
        self.tools = Path(tempfile.mkdtemp())
        runner._entry_points.cache_clear()

    def test_uv_tool_launcher_becomes_its_environments_python(self):
        env = fake_tool_env(self.tools, "skillguard-cli", "skillguard", "skillguard.cli:main")
        with mock.patch.object(runner, "_uv_tool_dirs", lambda: [self.tools]):
            cmd = runner.direct_command([r"C:\Users\x\.local\bin\skillguard.EXE", "scan", "a b"])
        self.assertEqual(cmd[0], str(env / "Scripts" / "python.exe"))
        self.assertEqual(cmd[1], "-c")
        self.assertIn("from skillguard.cli import main", cmd[2])
        self.assertEqual(cmd[3:], ["skillguard", "scan", "a b"])   # arguments pass through untouched

    def test_other_programs_are_left_alone(self):
        fake_tool_env(self.tools, "skillguard-cli", "skillguard", "skillguard.cli:main")
        with mock.patch.object(runner, "_uv_tool_dirs", lambda: [self.tools]):
            self.assertEqual(runner.direct_command(["git", "status"]), ["git", "status"])
            self.assertEqual(runner.direct_command([r"C:\go\bin\skill-validator.exe"]), [r"C:\go\bin\skill-validator.exe"])

    def test_bootstrap_runs_a_real_entry_point_with_its_arguments(self):
        # The generated -c program must behave like the console script: argv[0] is the script name and the
        # function's return value is the exit code.
        pkg = Path(tempfile.mkdtemp())
        (pkg / "fakecli.py").write_text("import sys\ndef main():\n    print('|'.join(sys.argv))\n    return 3\n",
                                        encoding="utf-8")
        code = runner._bootstrap("fakecli", "main")
        p = subprocess.run([sys.executable, "-c", code, "fakecli", "--flag", "x y"], capture_output=True, text=True,
                           cwd=pkg, env={**os.environ, "PYTHONPATH": str(pkg)}, creationflags=runner.NO_WINDOW)
        self.assertEqual(p.returncode, 3)
        self.assertEqual(p.stdout.strip(), "fakecli|--flag|x y")


@unittest.skipUnless(os.name == "nt", "launcher shims are a Windows workaround")
class ShimTest(unittest.TestCase):
    """Scanners start other uv tools themselves (SkillEvaluator runs `skillspector --version`). Those nested
    calls look the tool up on PATH, so a shim folder at the front of PATH must win the lookup and behave like
    the real console script."""

    def test_a_child_that_looks_a_tool_up_on_path_runs_the_shim(self):
        pkg = Path(tempfile.mkdtemp())
        (pkg / "fakecli.py").write_text("import sys\ndef main():\n    print('|'.join(sys.argv))\n    return 4\n",
                                        encoding="utf-8")
        shims = Path(tempfile.mkdtemp())
        runner.write_shims(shims, {"fakecli": (sys.executable, "fakecli", "main")})
        child = ("import shutil, subprocess, sys\n"
                 "exe = shutil.which('fakecli')\n"
                 "p = subprocess.run([exe, '--version', 'a b'], capture_output=True, text=True)\n"
                 "print(exe)\nprint(p.stdout.strip())\nsys.exit(p.returncode)\n")
        env = {**os.environ, "PATH": str(shims) + os.pathsep + os.environ["PATH"], "PYTHONPATH": str(pkg)}
        p = subprocess.run([sys.executable, "-c", child], capture_output=True, text=True, env=env,
                           creationflags=runner.NO_WINDOW, timeout=60)
        found, output = p.stdout.strip().splitlines()
        self.assertEqual(Path(found).parent, shims)
        self.assertEqual(output, "fakecli|--version|a b")
        self.assertEqual(p.returncode, 4)

    def test_run_puts_the_shim_folder_first_on_path(self):
        seen = {}

        def fake(cmd, **kw):
            seen.update(kw["env"])
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with mock.patch.object(runner.subprocess, "run", fake), \
                mock.patch.object(runner, "shim_dir", lambda: Path("C:/shims")):
            runner.run(["git", "--version"])
        self.assertTrue(seen["PATH"].startswith(str(Path("C:/shims")) + os.pathsep))


if __name__ == "__main__":
    unittest.main()
