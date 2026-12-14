"""Git marks its pack files read-only, and copies keep the flag. shutil.rmtree(ignore_errors=True) skips such
files on Windows without a word, and a folder left behind changes what happens next: a half-made clone gets a
zip unpacked inside it, a version folder blocks every later version, an install rollback nests the user's own
skill inside the leftover."""
import ast
import os
import shutil
import stat
import tempfile
import unittest
from pathlib import Path

from skillcheck import runner


class RemoveTreeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-rm-"))
        self.addCleanup(runner.remove_tree, self.tmp)

    def test_read_only_files_and_folders_are_removed(self):
        folder = self.tmp / "clone"
        (folder / ".git" / "objects").mkdir(parents=True)
        pack = folder / ".git" / "objects" / "pack.idx"
        pack.write_text("x", encoding="utf-8")
        os.chmod(pack, stat.S_IREAD)
        os.chmod(folder / ".git" / "objects", stat.S_IREAD | stat.S_IEXEC)

        self.assertTrue(runner.remove_tree(folder))
        self.assertFalse(folder.exists())

    def test_a_missing_folder_counts_as_removed(self):
        self.assertTrue(runner.remove_tree(self.tmp / "never-made"))

    def test_a_failure_rmtree_reports_with_another_call_is_reported_not_raised(self):
        # On Linux and macOS rmtree reports failures of os.open and os.close too; retrying those with a path alone
        # would raise TypeError, and recovery at engine start would then fail.
        from unittest import mock

        folder = self.tmp / "locked"
        folder.mkdir()

        def posix_rmtree(path, onexc=None, onerror=None):
            handler = onexc or onerror
            for func in (os.open, os.close, os.scandir, os.lstat):
                handler(func, str(path), PermissionError("denied"))

        with mock.patch.object(runner.shutil, "rmtree", posix_rmtree):
            self.assertFalse(runner.remove_tree(folder))

    def test_a_link_inside_the_tree_is_removed_not_followed(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "keep.md").write_text("keep", encoding="utf-8")
        tree = self.tmp / "tree"
        tree.mkdir()
        link = tree / "to-outside"
        try:
            os.symlink(outside, link, target_is_directory=True)
        except OSError:
            import subprocess
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True,
                           creationflags=runner.NO_WINDOW, check=True)

        self.assertTrue(runner.remove_tree(tree))
        self.assertEqual((outside / "keep.md").read_text(encoding="utf-8"), "keep")

    def test_no_module_deletes_a_folder_any_other_way(self):
        package = Path(runner.__file__).resolve().parent
        offenders = []
        for path in sorted(package.rglob("*.py")):
            if path == Path(runner.__file__).resolve():
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and \
                        node.func.attr == "rmtree":
                    offenders.append(f"{path.relative_to(package.parent)}:{node.lineno}")
                if isinstance(node, ast.ImportFrom) and node.module == "shutil" and \
                        any(a.name == "rmtree" for a in node.names):
                    offenders.append(f"{path.relative_to(package.parent)}:{node.lineno}")
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
