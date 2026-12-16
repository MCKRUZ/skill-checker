"""The guarded writer for Claude Code's Markdown files: a save never overwrites a change made meanwhile, keeps the
file's own line endings and byte-order mark, keeps a copy of what it replaced, writes through links instead of
replacing them, and refuses text it can't round-trip."""
import os
import tempfile
import unittest
from pathlib import Path

from skillcheck import text_files
from skillcheck.text_files import TextFileError, digest


class TextFilesTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.file = self.root / "agents" / "a.md"
        self.file.parent.mkdir(parents=True)
        self.backup = self.root / "backups" / "b1"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def put(self, data: bytes) -> str:
        self.file.write_bytes(data)
        return digest(data)

    def test_a_save_replaces_the_text_and_keeps_a_copy_of_what_it_replaced(self):
        v = self.put(b"old\n")
        before, after = text_files.write(self.file, "new\n", v, self.backup)
        self.assertEqual(self.file.read_bytes(), b"new\n")
        self.assertEqual(self.backup.read_bytes(), b"old\n")
        self.assertEqual((before, after), (v, digest(b"new\n")))
        self.assertFalse(list(self.file.parent.glob("*.skillcheck-tmp")))

    def test_a_file_changed_since_it_was_opened_is_not_overwritten(self):
        seen = self.put(b"old\n")
        self.put(b"someone else's edit\n")
        with self.assertRaisesRegex(TextFileError, "changed outside skillcheck"):
            text_files.write(self.file, "mine\n", seen, self.backup)
        self.assertEqual(self.file.read_bytes(), b"someone else's edit\n")

    def test_a_save_keeps_windows_line_endings_and_the_byte_order_mark(self):
        v = self.put(text_files.BOM + b"---\r\nname: a\r\n---\r\nBody\r\n")
        text = text_files.decode(self.file.read_bytes())
        self.assertEqual(text, "---\nname: a\n---\nBody\n")
        text_files.write(self.file, text.replace("Body", "New body"), v, self.backup)
        self.assertEqual(self.file.read_bytes(), text_files.BOM + b"---\r\nname: a\r\n---\r\nNew body\r\n")

    def test_text_that_fails_the_check_is_not_written(self):
        v = self.put(b"old\n")

        def check(text: str) -> None:
            if "bad" in text:
                raise TextFileError("not fit")

        with self.assertRaisesRegex(TextFileError, "not fit"):
            text_files.write(self.file, "bad\n", v, self.backup, check)
        self.assertEqual(self.file.read_bytes(), b"old\n")

    def test_a_file_that_isnt_utf8_is_refused_rather_than_garbled(self):
        v = self.put("café\n".encode("cp1252"))
        with self.assertRaisesRegex(TextFileError, "isn't UTF-8"):
            text_files.decode(self.file.read_bytes())
        with self.assertRaisesRegex(TextFileError, "isn't UTF-8"):
            text_files.write(self.file, "cafe\n", v, self.backup)
        self.assertEqual(self.file.read_bytes(), "café\n".encode("cp1252"))

    def test_a_linked_file_is_written_where_the_link_points_and_stays_a_link(self):
        target = self.root / "library" / "a.md"
        target.parent.mkdir()
        target.write_bytes(b"old\n")
        self.file.unlink(missing_ok=True)
        try:
            os.symlink(target, self.file)
        except OSError:
            self.skipTest("this account can't make file symlinks")
        text_files.write(self.file, "new\n", digest(b"old\n"), self.backup)
        self.assertTrue(self.file.is_symlink())
        self.assertEqual(target.read_bytes(), b"new\n")

    def test_restore_puts_exact_bytes_back_only_over_the_version_it_expects(self):
        self.put(b"after\n")
        with self.assertRaisesRegex(TextFileError, "changed outside skillcheck"):
            text_files.restore(self.file, b"before\n", digest(b"other\n"), self.backup)
        text_files.restore(self.file, b"before\r\n", digest(b"after\n"), self.backup)
        self.assertEqual(self.file.read_bytes(), b"before\r\n")

    def test_move_sets_a_file_aside_and_refuses_to_overwrite_or_move_a_changed_file(self):
        v = self.put(b"x\n")
        aside = self.root / "aside" / "a.md"
        with self.assertRaisesRegex(TextFileError, "changed outside skillcheck"):
            text_files.move(self.file, aside, digest(b"y\n"))
        text_files.move(self.file, aside, v)
        self.assertFalse(self.file.exists())
        self.assertEqual(aside.read_bytes(), b"x\n")
        self.file.write_bytes(b"a new one\n")
        with self.assertRaisesRegex(TextFileError, "already exists"):
            text_files.move(aside, self.file, v)


if __name__ == "__main__":
    unittest.main()
