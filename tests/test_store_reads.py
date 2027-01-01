"""Reading the database while something else uses it: page requests must not queue behind each other or a long write."""
from __future__ import annotations

import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from skillcheck.runner import remove_tree
from skillcheck.service.store import Store


class StoreReads(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-store-"))
        self.addCleanup(remove_tree, self.tmp)
        self.store = Store(self.tmp / "app.db")
        self.addCleanup(self.store.close)
        self.store.set_setting("colour", "red")

    def test_a_read_does_not_wait_for_another_threads_transaction(self):
        seen: list = []
        with self.store.transaction() as db:
            db.execute("UPDATE settings SET value_json = '\"blue\"' WHERE key = 'colour'")
            reader = threading.Thread(target=lambda: seen.append(self.store.get_setting("colour")), daemon=True)
            reader.start()
            reader.join(5)
            self.assertEqual(seen, ["red"])         # answered meanwhile, with what is committed
        self.assertEqual(self.store.get_setting("colour"), "blue")

    def test_a_transaction_reads_its_own_changes(self):
        with self.store.transaction() as db:
            db.execute("UPDATE settings SET value_json = '\"blue\"' WHERE key = 'colour'")
            self.assertEqual(self.store.get_setting("colour"), "blue")

    def test_a_write_is_seen_by_the_next_read_on_any_thread(self):
        for n in range(20):
            self.store.set_setting("n", n)
            seen: list = []
            reader = threading.Thread(target=lambda: seen.append(self.store.get_setting("n")))
            reader.start()
            reader.join(5)
            self.assertEqual(seen, [n])

    def test_the_read_helpers_cannot_write(self):
        with self.assertRaises(sqlite3.OperationalError):
            self.store.one("DELETE FROM settings")
        self.assertEqual(self.store.get_setting("colour"), "red")

    def test_reading_after_close_fails_instead_of_opening_the_file_again(self):
        self.store.close()
        with self.assertRaises(sqlite3.ProgrammingError):
            self.store.get_setting("colour")


if __name__ == "__main__":
    unittest.main()
