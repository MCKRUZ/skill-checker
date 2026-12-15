"""A project's display name must say which folder it is, even when the folder's own name doesn't."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path, PurePath

from skillcheck import claude_code
from skillcheck.runner import remove_tree
from skillcheck.service.api import Service
from skillcheck.service.protocol import Channel

from test_claude_code_sources import write_json
from test_mcp_switch import Sink


def joined(*parts: str) -> str:
    return str(PurePath(*parts))


class ProjectLabelTest(unittest.TestCase):
    def test_a_distinct_folder_name_stays_as_it_is(self):
        self.assertEqual(claude_code.project_label(Path("C:/Code/skill-checker")), "skill-checker")

    def test_a_vague_folder_name_takes_its_parent(self):
        self.assertEqual(claude_code.project_label(Path("C:/CodeRepos/ApplicationTemplate/src")),
                         joined("ApplicationTemplate", "src"))

    def test_vague_names_are_matched_whatever_their_case(self):
        self.assertEqual(claude_code.project_label(Path("C:/Work/Billing/Src")), joined("Billing", "Src"))

    def test_a_vague_parent_takes_its_own_parent_too(self):
        self.assertEqual(claude_code.project_label(Path("C:/Work/Billing/app/src")), joined("Billing", "app", "src"))

    def test_a_vague_folder_on_a_drive_root_shows_the_whole_path(self):
        self.assertEqual(claude_code.project_label(Path("C:/temp")), str(Path("C:/temp")))

    def test_a_distinct_folder_on_a_drive_root_stays_as_it_is(self):
        self.assertEqual(claude_code.project_label(Path("C:/Users")), "Users")

    def test_a_drive_root_shows_the_whole_path(self):
        self.assertEqual(claude_code.project_label(Path("C:/")), str(Path("C:/")))


class ProjectLabelsTest(unittest.TestCase):
    def test_folders_with_the_same_name_take_parents_until_each_is_unique(self):
        outer, inner = Path("C:/Docs/Code Repos/openclaw"), Path("C:/Docs/Code Repos/openclaw/openclaw")
        labels = claude_code.project_labels([outer, inner, Path("C:/Code/alpha")])
        self.assertEqual(labels, {outer: joined("Code Repos", "openclaw"), inner: joined("openclaw", "openclaw"),
                                  Path("C:/Code/alpha"): "alpha"})

    def test_a_clash_that_reaches_the_drive_shows_the_whole_path(self):
        a, b = Path("C:/Tools"), Path("C:/Billing/Tools")
        self.assertEqual(claude_code.project_labels([a, b]), {a: str(a), b: joined("Billing", "Tools")})

    def test_a_name_clash_is_found_whatever_the_case(self):
        a, b = Path("C:/Code/One/Tools"), Path("C:/Code/Two/tools")
        self.assertEqual(claude_code.project_labels([a, b]), {a: joined("One", "Tools"), b: joined("Two", "tools")})

    def test_unique_names_keep_the_single_label(self):
        paths = [Path("C:/CodeRepos/ApplicationTemplate/src"), Path("C:/Code/alpha"), Path("D:/")]
        self.assertEqual(claude_code.project_labels(paths), {p: claude_code.project_label(p) for p in paths})


class ListedNamesTest(unittest.TestCase):
    """The names the pages show come from the engine, so every project picker tells the projects apart."""

    def test_the_server_list_and_project_picker_name_each_project_apart(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(remove_tree, tmp)
        outer, inner, src = tmp / "Lab" / "openclaw", tmp / "Lab" / "openclaw" / "openclaw", tmp / "Template" / "src"
        for p in (inner, src):
            p.mkdir(parents=True)
        write_json(tmp / "home" / ".claude.json", {"projects": {p.as_posix(): {} for p in (outer, inner, src)}})
        service = Service(Channel(Sink()), home=tmp / "app-home", makers=[], claude_home=tmp / "home")
        self.addCleanup(service.store.close)
        call = service.handlers()
        want = {str(outer): joined("Lab", "openclaw"), str(inner): joined("openclaw", "openclaw"),
                str(src): joined("Template", "src")}
        self.assertEqual({p["path"]: p["name"] for p in call["servers.list"]({})["projects"]}, want)
        self.assertEqual({p["path"]: p["name"] for p in call["reorg.projects"]({})}, want)


if __name__ == "__main__":
    unittest.main()
