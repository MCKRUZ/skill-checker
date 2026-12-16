"""A table exported from the app: written only as a .csv file where the person chose, readable by Excel."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from skillcheck.runner import remove_tree
from skillcheck.service.api import Service
from skillcheck.service.protocol import ApiError, Channel
from skillcheck.service.table_export import MAX_CSV_CHARS, save_csv


class SaveCsvTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-export-"))
        self.addCleanup(remove_tree, self.tmp)

    def test_writes_utf8_with_a_byte_order_mark_so_excel_reads_accents(self) -> None:
        target = self.tmp / "skills.csv"
        result = save_csv(str(target), "Name,Runs\r\ncafé,3\r\n")
        raw = target.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertEqual(raw[3:].decode("utf-8"), "Name,Runs\r\ncafé,3\r\n")
        self.assertEqual(result, {"path": str(target), "bytes": len(raw)})

    def test_replaces_a_file_the_person_chose_to_overwrite(self) -> None:
        target = self.tmp / "Skills.CSV"
        target.write_text("old", encoding="utf-8")
        save_csv(str(target), "new\r\n")
        self.assertEqual(target.read_bytes()[3:], b"new\r\n")

    def test_refuses_anything_but_a_csv_file(self) -> None:
        for name in ("skills.txt", "skills.csv.exe", "skills", ".bashrc"):
            with self.subTest(name=name), self.assertRaises(ApiError):
                save_csv(str(self.tmp / name), "x")
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_refuses_a_relative_path_a_missing_folder_and_a_folder(self) -> None:
        (self.tmp / "dir.csv").mkdir()
        for path in ("skills.csv", str(self.tmp / "gone" / "skills.csv"), str(self.tmp / "dir.csv")):
            with self.subTest(path=path), self.assertRaises(ApiError):
                save_csv(path, "x")

    def test_refuses_text_too_large_for_a_table(self) -> None:
        with self.assertRaises(ApiError):
            save_csv(str(self.tmp / "big.csv"), "x" * (MAX_CSV_CHARS + 1))
        self.assertFalse((self.tmp / "big.csv").exists())

    def test_the_app_reaches_it_as_files_save_csv(self) -> None:
        service = Service(Channel(Sink()), home=self.tmp / "home", makers=[], claude_home=self.tmp)
        self.addCleanup(service.store.close)
        target = self.tmp / "out.csv"
        service.handlers()["files.save_csv"]({"path": str(target), "text": "a\r\n"})
        self.assertEqual(target.read_bytes(), b"\xef\xbb\xbfa\r\n")
        with self.assertRaises(ApiError):
            service.handlers()["files.save_csv"]({"path": str(target)})


class Sink:
    def write(self, text: str) -> None:
        pass

    def flush(self) -> None:
        pass


if __name__ == "__main__":
    unittest.main()
