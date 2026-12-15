"""The guarded settings writer: every way of writing a value (the section/key form used for skill and plugin
switches, and the key-path form used for ~/.claude.json's per-project lists) goes through the same refusals,
keeps everything it doesn't change, keeps a copy of the exact bytes it replaced, and survives Claude Code
rewriting the file at the same moment. Everything runs in a temporary folder, never the real home."""
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skillcheck import switches
from skillcheck.runner import remove_tree

PROJECT = "C:/x/proj"


class Form:
    """One way of calling the writer: the file it writes, the key path it changes, and how it's called."""

    def __init__(self, label: str, file: Path, keys: tuple, value, call) -> None:
        self.label, self.file, self.keys, self.value, self.call = label, file, keys, value, call


def value_at(data, keys):
    for k in keys:
        if not isinstance(data, dict):
            return None
        data = data.get(k)
    return data


def without(data: dict, keys: tuple) -> dict:
    """A copy of data with the leaf at keys removed (parents kept), for comparing everything else."""
    data = json.loads(json.dumps(data))
    node = data
    for k in keys[:-1]:
        node = node.get(k) if isinstance(node, dict) else None
    if isinstance(node, dict):
        node.pop(keys[-1], None)
    return data


def put(data: dict, keys: tuple, value) -> dict:
    data = json.loads(json.dumps(data))
    node = data
    for k in keys[:-1]:
        node = node.setdefault(k, {})
    node[keys[-1]] = value
    return data


def save(file: Path, data: dict) -> bytes:
    """Write as a Windows editor might: byte-order mark and CRLF line ends. Returns the exact bytes."""
    raw = b"\xef\xbb\xbf" + json.dumps(data, indent=2, ensure_ascii=False).replace("\n", "\r\n").encode("utf-8")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(raw)
    return raw


class GuardedWriteTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-writer-"))
        self.addCleanup(remove_tree, self.tmp)
        self.home = self.tmp / "home"
        self.bak = 0

    def backup_dir(self) -> Path:
        self.bak += 1
        return self.tmp / "bak" / str(self.bak)

    def forms(self) -> list[Form]:
        user = switches.user_file(self.home)
        dot = self.home / ".claude.json"
        mcp = ("projects", PROJECT, "disabledMcpServers")
        return [
            Form("section/key", user, (switches.SKILLS, "own-a"), "off",
                 lambda v, e, b: switches.write(user, switches.SKILLS, "own-a", v, e, b)),
            Form("key path, depth 2", user, (switches.PLUGINS, "p@m"), False,
                 lambda v, e, b: switches.write_path(user, (switches.PLUGINS, "p@m"), v, e, b)),
            Form("key path, ~/.claude.json", dot, mcp, ["srv-a"],
                 lambda v, e, b: switches.write_path(dot, mcp, v, e, b)),
        ]

    def seed(self, form: Form, leaf=None) -> tuple[dict, bytes]:
        """A file full of keys skillcheck knows nothing about, at the top and next to the leaf."""
        data = {"theme": "dark", "numUnknown": [1, 2.5, -0.0001, 12345678901234567890, None, True, "ü \"q\""],
                "projects": {"C:/other": {"allowedTools": ["Bash"], "history": [{"display": "hi"}]}}}
        data = put(data, form.keys[:-1] + ("siblingUnknown",), {"keep": [1, {"me": "too"}]})
        if leaf is not None:
            data = put(data, form.keys, leaf)
        return data, save(form.file, data)

    def racer(self, form: Form, change, on_calls: set[int]):
        """Stand in for Claude Code rewriting the file while skillcheck writes it. The writer reads the file's
        bytes twice per attempt: once to work from, once just before replacing it; the racer rewrites the file
        just before the given reads (2 = the first attempt's check, 4 = the retry's check)."""
        real = switches._read_bytes
        calls = []

        def read_bytes(path: Path):
            calls.append(path)
            if len(calls) in on_calls:
                data = json.loads(form.file.read_text(encoding="utf-8-sig"))
                form.file.write_text(json.dumps(change(data, len(calls)), indent=2), encoding="utf-8")
            return real(path)
        return mock.patch.object(switches, "_read_bytes", side_effect=read_bytes)

    def assert_unchanged(self, form: Form, raw: bytes) -> None:
        self.assertEqual(form.file.read_bytes(), raw)
        self.assert_no_temp_file(form)

    def assert_no_temp_file(self, form: Form) -> None:
        self.assertEqual([p.name for p in form.file.parent.iterdir() if p.name.endswith(".skillcheck-tmp")], [])

    # ------------------------------------------------------------------ what a write keeps
    def test_a_write_changes_only_its_value_and_keeps_a_copy_of_the_exact_bytes_it_replaced(self) -> None:
        for form in self.forms():
            with self.subTest(form.label):
                data, raw = self.seed(form)
                bak = self.backup_dir()
                form.call(form.value, None, bak)
                after = switches.read(form.file)
                self.assertEqual(value_at(after, form.keys), form.value)
                self.assertEqual(without(after, form.keys), without(data, form.keys))
                self.assertEqual([p.read_bytes() for p in bak.iterdir()], [raw])

    def test_a_missing_file_and_missing_parents_are_created(self) -> None:
        for form in self.forms():
            with self.subTest(form.label):
                form.file.unlink(missing_ok=True)
                bak = self.backup_dir()
                form.call(form.value, None, bak)
                self.assertEqual(switches.read(form.file), put({}, form.keys, form.value))
                self.assertFalse(bak.exists(), "nothing to copy when there was no file")

    # ------------------------------------------------------------------ refusals
    def test_a_value_changed_since_the_caller_looked_is_refused(self) -> None:
        for form in self.forms():
            with self.subTest(form.label):
                _, raw = self.seed(form, leaf="someone-else")
                with self.assertRaisesRegex(switches.SettingsError, "changed outside skillcheck"):
                    form.call(form.value, None, self.backup_dir())
                self.assert_unchanged(form, raw)

    def test_a_file_that_isnt_json_or_is_empty_is_refused_never_replaced_by_a_near_empty_one(self) -> None:
        for form in self.forms():
            for text in ("{not json", "", "  \r\n", "[1, 2]", "\xff"):
                with self.subTest(form.label, text=text):
                    form.file.parent.mkdir(parents=True, exist_ok=True)
                    raw = text.encode("latin-1")
                    form.file.write_bytes(raw)
                    with self.assertRaises(switches.SettingsError):
                        form.call(form.value, None, self.backup_dir())
                    self.assert_unchanged(form, raw)

    def test_a_parent_on_the_path_that_isnt_an_object_is_refused(self) -> None:
        for form in self.forms():
            for depth in range(1, len(form.keys)):
                for odd in (["a list"], "a string", 3):
                    with self.subTest(form.label, depth=depth, odd=odd):
                        data, _ = self.seed(form)
                        raw = save(form.file, put(data, form.keys[:depth], odd))
                        with self.assertRaisesRegex(switches.SettingsError, "isn't an object"):
                            form.call(form.value, None, self.backup_dir())
                        self.assert_unchanged(form, raw)

    # ------------------------------------------------------------------ Claude Code writing at the same moment
    def test_a_file_rewritten_during_the_write_is_retried_once_from_a_fresh_read(self) -> None:
        for form in self.forms():
            with self.subTest(form.label):
                self.seed(form)
                with self.racer(form, lambda d, n: {**d, "racer": n}, {2}):
                    form.call(form.value, None, self.backup_dir())
                after = switches.read(form.file)
                self.assertEqual(after["racer"], 2, "Claude Code's own change survives")
                self.assertEqual(value_at(after, form.keys), form.value)

    def test_a_file_rewritten_again_during_the_retry_is_left_as_claude_code_wrote_it(self) -> None:
        for form in self.forms():
            with self.subTest(form.label):
                self.seed(form)
                with self.racer(form, lambda d, n: {**d, "racer": n}, {2, 4}):
                    with self.assertRaisesRegex(switches.SettingsError, "at the same moment; nothing was changed"):
                        form.call(form.value, None, self.backup_dir())
                after = switches.read(form.file)
                self.assertEqual(after["racer"], 4)
                self.assertIsNone(value_at(after, form.keys))
                self.assert_no_temp_file(form)

    def test_a_race_that_changes_the_value_itself_is_a_refusal_not_a_retry(self) -> None:
        for form in self.forms():
            with self.subTest(form.label):
                self.seed(form)
                with self.racer(form, lambda d, n: put(d, form.keys, "racer-value"), {2}):
                    with self.assertRaisesRegex(switches.SettingsError, "changed outside skillcheck"):
                        form.call(form.value, None, self.backup_dir())
                self.assertEqual(value_at(switches.read(form.file), form.keys), "racer-value")

    def test_a_change_that_doesnt_read_back_is_reported(self) -> None:
        for form in self.forms():
            with self.subTest(form.label):
                _, raw = self.seed(form)
                with mock.patch.object(switches.os, "replace"):     # the replace silently does nothing
                    with self.assertRaisesRegex(switches.SettingsError, "didn't keep the change"):
                        form.call(form.value, None, self.backup_dir())
                self.assert_unchanged(form, raw)

    # ------------------------------------------------------------------ removing
    def test_removing_the_last_entry_of_a_section_removes_the_section_in_the_section_key_form(self) -> None:
        form = self.forms()[0]
        data, _ = self.seed(form, leaf=form.value)
        data = put(data, form.keys[:-1], {form.keys[-1]: form.value})     # the section's only entry
        save(form.file, data)
        form.call(None, form.value, self.backup_dir())
        self.assertNotIn(form.keys[0], switches.read(form.file))

    def test_removing_by_key_path_removes_only_the_leaf_and_keeps_its_now_empty_parent(self) -> None:
        for form in self.forms()[1:]:
            with self.subTest(form.label):
                data, _ = self.seed(form)
                save(form.file, put(data, form.keys[:-1], {form.keys[-1]: form.value}))
                form.call(None, form.value, self.backup_dir())
                self.assertEqual(value_at(switches.read(form.file), form.keys[:-1]), {},
                                 "a project's entry holds Claude Code's other state for it: never drop it")

    def test_removing_what_isnt_there_creates_no_parents(self) -> None:
        for form in self.forms():
            with self.subTest(form.label):
                data, _ = self.seed(form)
                save(form.file, {k: v for k, v in data.items() if k != form.keys[0]})
                form.call(None, None, self.backup_dir())
                self.assertNotIn(form.keys[0], switches.read(form.file))

    def test_emptying_a_list_keeps_it_as_an_empty_list(self) -> None:
        form = self.forms()[2]
        self.seed(form, leaf=["srv-a"])
        form.call([], ["srv-a"], self.backup_dir())
        self.assertEqual(value_at(switches.read(form.file), form.keys), [])




@unittest.skipIf(os.name == "nt", "Windows files take their access rules from the folder, not from a mode")
class PrivateCopiesTest(unittest.TestCase):
    """~/.claude.json holds servers' env values, keys included, and Claude Code keeps it readable by its owner only.
    Nothing the writer leaves behind may be more readable than the file it replaced: not the new file, not the
    backup copy, not the backup folder."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(remove_tree, self.tmp)

    def test_the_new_file_and_the_backup_stay_owner_only(self) -> None:
        config = self.tmp / ".claude.json"
        config.write_text(json.dumps({"projects": {}}), encoding="utf-8")
        config.chmod(0o600)
        old = os.umask(0o022)       # the usual default, under which a plain write is readable by everyone
        self.addCleanup(os.umask, old)
        backups = self.tmp / "bak"
        switches.set_members(config, [(("projects", "/p", "disabledMcpServers"), "s", True, False)], backups)
        mode = lambda f: stat.S_IMODE(f.stat().st_mode)
        self.assertEqual(mode(config), 0o600)
        self.assertEqual([mode(f) for f in backups.iterdir()], [0o600])
        self.assertEqual(mode(backups), 0o700)


if __name__ == "__main__":
    unittest.main()
