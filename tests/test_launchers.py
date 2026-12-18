"""On Windows, uv puts each tool behind a small unsigned .exe launcher. Antivirus can hold those launchers at
process start indefinitely (observed: Avast, thread stuck 'Initialized'), while the tool's own python.exe runs
fine. So the engine runs uv tools through their environment's interpreter instead of the launcher."""
from __future__ import annotations

import os
import shutil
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

        class FakeChild:
            pid, returncode = 1, 0

            def __init__(self, cmd, **kw):
                seen.update(kw["env"])

            def communicate(self, timeout=None):
                return "", ""

            def poll(self):
                return 0

        with mock.patch.object(runner.subprocess, "Popen", FakeChild), \
                mock.patch.object(runner, "shim_dir", lambda: Path("C:/shims")):
            runner.run(["git", "--version"])
        self.assertTrue(seen["PATH"].startswith(str(Path("C:/shims")) + os.pathsep))


if __name__ == "__main__":
    unittest.main()


class SkillEvaluatorScannerTest(unittest.TestCase):
    """SkillEvaluator starts bandit/semgrep/skillspector by absolute path next to its own python, so PATH shims
    never apply; every SkillEvaluator tier must hand it the shims through its *_PATH override variables."""

    def test_every_tier_passes_the_scanner_overrides(self):
        from unittest import mock

        from skillcheck.adapters import live, quality
        from skillcheck.runner import ProcResult

        shims = Path(tempfile.mkdtemp(prefix="shims-"))
        self.addCleanup(shutil.rmtree, shims, True)
        for name in ("bandit", "skillspector"):
            (shims / f"{name}.cmd").write_text("@echo off\r\n", encoding="utf-8")
        root = Path(tempfile.mkdtemp(prefix="se-skill-"))
        self.addCleanup(shutil.rmtree, root, True)
        from skillcheck.adapters.base import Context
        from skillcheck.targets import load_skill

        def launches(folder: str) -> list[tuple[dict, bool]]:
            skill_dir = root / folder
            skill_dir.mkdir()
            (skill_dir / "SKILL.md").write_text("---\nname: s\ndescription: d\n---\n", encoding="utf-8")
            skill = load_skill(skill_dir, root)
            seen = []

            def fake_run(cmd, timeout=300, cwd=None, env=None, shims=True, **_):
                if "--version" in cmd:      # Tier 3's harbor start-up check: never start the real harbor here
                    return ProcResult(0, "harbor 0.27.0", "", 0.1)
                seen.append((env or {}, shims))
                return ProcResult(1, "", "boom", 0.1)

            with mock.patch.object(quality, "shim_dir", return_value=shims), \
                    mock.patch.object(quality, "run", fake_run), mock.patch.object(live, "stream", fake_run), \
                    mock.patch.object(live.SkillEvaluatorT3, "_harbor_path", staticmethod(lambda: Path("harbor.exe"))):
                for cls in (quality.SkillEvaluatorT1, quality.SkillEvaluatorT2, live.SkillEvaluatorT3):
                    with mock.patch.object(cls, "binary", return_value="skillevaluator"):
                        cls().run(skill, Context(out_dir=root))
            self.assertEqual(len(seen), 3)
            return seen

        for env, on_path in launches("s"):
            self.assertTrue(on_path)
            self.assertEqual(env.get("SKILLEVALUATOR_BANDIT_PATH"), str(shims / "bandit.cmd"))
            self.assertEqual(env.get("SKILLEVALUATOR_SKILLSPECTOR_PATH"), str(shims / "skillspector.cmd"))
            self.assertNotIn("SKILLEVALUATOR_SEMGREP_PATH", env)    # no shim, so SkillEvaluator's own lookup
        # A skill named so cmd.exe would run part of it: no shim reaches SkillEvaluator either way.
        for env, on_path in launches("evil&calc"):
            self.assertFalse(on_path)
            self.assertFalse([k for k in env if k in quality.SE_SCANNER_OVERRIDES])
