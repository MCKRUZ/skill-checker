"""Who made each skill: you, or someone it was downloaded from. Local records decide first (a hand-set label, a
plugin, the skill installer's record, skillcheck's own install, a git copy); only what is left is looked up in the
public skills directory, by name. The network is a stand-in here: nothing leaves the machine."""
import os
import tempfile
import unittest
from pathlib import Path

from skillcheck.service.provenance import Lookup, Provenance, RateLimited, Unreachable, git_remote
from skillcheck.service.settings import Settings
from skillcheck.service.store import Store, new_id, now
from test_claude_code_sources import link, skill

MINE = "---\nname: ponytail\ndescription: Lean senior dev mode with no code and options first\n---\n" \
       "Always start by listing three options and their tradeoffs.\nNever write code before the user picks one.\n"
OTHER = "---\nname: idea-pipeline\ndescription: Turns research papers into startup ideas\n---\n" \
        "Read the arxiv feed every morning and score each paper.\n"


def git_repo(folder: Path, url: str) -> None:
    (folder / ".git").mkdir(parents=True, exist_ok=True)
    (folder / ".git" / "config").write_text(f'[core]\n\tbare = false\n[remote "origin"]\n\turl = {url}\n',
                                            encoding="utf-8")


class FakeNet:
    """The skills directory and GitHub, as dictionaries. Records every address asked for."""

    def __init__(self) -> None:
        self.directory: dict[str, list[dict]] = {}
        self.trees: dict[str, list[str]] = {}
        self.files: dict[str, str] = {}
        self.asked: list[str] = []
        self.limited = False
        self.reads_left: int | None = None   # GitHub reads allowed before the hourly limit trips

    def search(self, query: str, limit: int = 40) -> list[dict]:
        self.asked.append("search:" + query)
        return self.directory.get(query, [])

    def tree(self, repo: str) -> list[dict]:
        self.asked.append("tree:" + repo)
        if self.limited or self.reads_left == 0:
            raise RateLimited("GitHub's hourly limit")
        if self.reads_left is not None:
            self.reads_left -= 1
        if repo not in self.trees:
            raise Unreachable("404")
        return [{"path": p, "sha": p} for p in self.trees[repo]]

    def text(self, repo: str, path: str) -> str:
        self.asked.append(f"file:{repo}/{path}")
        return self.files[f"{repo}/{path}"]

    def lookup(self) -> Lookup:
        return Lookup(search=self.search, tree=self.tree, text=self.text)


def hit(source: str, name: str) -> dict:
    return {"source": source, "skill": name, "name": name, "installs": 10, "url": f"https://skills.sh/{source}/{name}"}


class FakeJob:
    def __init__(self) -> None:
        self.steps: list[str] = []

    def step(self, text: str, **_extra) -> None:
        self.steps.append(text)


class ProvenanceTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "home"
        self.skills = self.home / ".claude" / "skills"
        self.skills.mkdir(parents=True)
        (self.home / ".gitconfig").write_text("[user]\n\tname = MCKRUZ\n", encoding="utf-8")
        self.store = Store(self.root / "app.db")
        self.addCleanup(self.store.close)
        self.settings = Settings(self.store)
        self.net = FakeNet()
        self.prov = Provenance(self.store, self.settings, self.home, lookup=self.net.lookup())
        os.environ.pop("SKILLCHECK_OFFLINE", None)

    def entry(self, folder: Path, **extra) -> dict:
        base = {"ref": f"local:{folder}", "name": folder.name, "path": str(folder), "via": "own", "repo": "",
                "plugin": "", "install": None}
        return {**base, **extra}

    def own(self, name: str, text: str | None = None) -> dict:
        folder = skill(self.skills / name)
        if text:
            (folder / "SKILL.md").write_text(text, encoding="utf-8")
        return self.entry(folder)

    # ------------------------------------------------------------------ local records
    def test_a_plugin_skill_was_downloaded_with_its_plugin(self):
        made = self.prov.label(self.entry(self.root / "p" / "x", via="plugin", plugin="design@market"))
        self.assertEqual(("downloaded", "design"), (made["kind"], made["source"]))

    def test_a_skill_pack_names_the_repo_the_installer_took_it_from(self):
        made = self.prov.label(self.entry(self.root / "x", via="pack", repo="dietrichgebert/ponytail"))
        self.assertEqual(("downloaded", "dietrichgebert/ponytail", "https://github.com/dietrichgebert/ponytail"),
                         (made["kind"], made["source"], made["url"]))

    def test_a_skill_skillcheck_installed_from_github_or_made_keeps_that_origin(self):
        for origin, kind in (({"type": "github", "owner": "blader", "repo": "humanizer"}, "downloaded"),
                             ({"type": "made"}, "made")):
            sid = new_id("skill")
            self.store.insert("skills", {"id": sid, "name": "s", "origin_type": origin["type"], "origin_ref": sid,
                                         "origin": origin, "created_at": now(), "updated_at": now()})
            inst = self.store.insert("installs", {"id": new_id("inst"), "skill_id": sid, "version_id": "v",
                                                  "target_path": "t", "verdict": "PASS", "digest": "d",
                                                  "installed_at": now()})
            made = self.prov.label({**self.own(f"s-{kind}"), "install": {"id": inst["id"]}})
            self.assertEqual(kind, made["kind"])

    def test_a_git_copy_of_someone_elses_repo_was_downloaded(self):
        e = self.own("humanizer")
        git_repo(Path(e["path"]), "https://github.com/blader/humanizer.git")
        made = self.prov.label(e)
        self.assertEqual(("downloaded", "blader/humanizer"), (made["kind"], made["source"]))
        self.assertIn("github.com/blader/humanizer", made["reason"])

    def test_a_git_copy_of_your_own_repo_is_yours(self):
        e = self.own("skeptic")
        git_repo(Path(e["path"]), "git@github.com:mckruz/skeptic-skill.git")
        self.assertEqual(("made", "mckruz/skeptic-skill"), (self.prov.label(e)["kind"], self.prov.label(e)["source"]))

    def test_your_github_names_can_be_set_instead_of_gits_user_name(self):
        self.settings.update({"github_names": ["blader"]})
        e = self.own("humanizer")
        git_repo(Path(e["path"]), "https://github.com/blader/humanizer")
        self.assertEqual("made", self.prov.label(e)["kind"])

    def test_a_link_is_followed_to_the_repo_it_sits_in(self):
        repo = self.root / "code" / "pluralsight-skill"
        git_repo(repo, "https://github.com/MCKRUZ/pluralsight-skill")
        target = skill(repo / ".claude" / "skills" / "ps-audio")
        link(self.skills / "ps-audio", target)
        made = self.prov.label(self.entry(self.skills / "ps-audio", via="project_link"))
        self.assertEqual(("made", "MCKRUZ/pluralsight-skill"), (made["kind"], made["source"]))

    def test_a_repo_that_holds_the_whole_skills_folder_says_nothing_about_one_skill(self):
        git_repo(self.home / ".claude", "https://github.com/someone/dotfiles")
        folder = skill(self.skills / "plain")
        self.assertIsNone(git_remote(folder, self.skills))
        self.assertEqual("unchecked", self.prov.label(self.entry(folder))["kind"])

    # ------------------------------------------------------------------ the directory lookup
    def test_a_name_and_text_match_in_the_directory_is_probably_a_download(self):
        e = self.own("ponytail", MINE)
        self.net.directory["ponytail"] = [hit("dietrichgebert/ponytail", "ponytail")]
        self.net.trees["dietrichgebert/ponytail"] = ["README.md", ".cursor-plugin/skills/ponytail/SKILL.md"]
        self.net.files["dietrichgebert/ponytail/.cursor-plugin/skills/ponytail/SKILL.md"] = MINE + "More.\n"
        self.prov.check(FakeJob(), [e])
        made = self.prov.label(e)
        self.assertEqual(("probably", "dietrichgebert/ponytail"), (made["kind"], made["source"]))

    def test_the_name_is_the_only_thing_sent_to_the_directory(self):
        e = self.own("ponytail", MINE)
        self.prov.check(FakeJob(), [e])
        self.assertEqual(["search:ponytail"], self.net.asked)

    def test_a_different_skill_with_the_same_name_leaves_it_yours(self):
        e = self.own("idea-pipeline", MINE.replace("ponytail", "idea-pipeline"))
        self.net.directory["idea-pipeline"] = [hit("aeonfun/aeon", "idea-pipeline")]
        self.net.trees["aeonfun/aeon"] = ["skills/idea-pipeline/SKILL.md"]
        self.net.files["aeonfun/aeon/skills/idea-pipeline/SKILL.md"] = OTHER
        self.prov.check(FakeJob(), [e])
        made = self.prov.label(e)
        self.assertEqual("made", made["kind"])
        self.assertIn("aeonfun/aeon", made["reason"])

    def test_a_directory_match_under_your_own_github_name_is_yours(self):
        e = self.own("repo-harvest", MINE.replace("ponytail", "repo-harvest"))
        self.net.directory["repo-harvest"] = [hit("MCKRUZ/claude-skills", "repo-harvest")]
        self.prov.check(FakeJob(), [e])
        self.assertEqual(("made", "MCKRUZ/claude-skills"), (self.prov.label(e)["kind"], self.prov.label(e)["source"]))

    def test_no_copy_in_the_directory_is_yours_and_says_how_thin_that_is(self):
        e = self.own("executive-eye")
        self.prov.check(FakeJob(), [e])
        made = self.prov.label(e)
        self.assertEqual("made", made["kind"])
        self.assertIn("No copy found in the public skills directory", made["reason"])

    def test_an_unreadable_candidate_leaves_it_not_checked_never_yours(self):
        e = self.own("ponytail", MINE)
        self.net.directory["ponytail"] = [hit("gone/repo", "ponytail")]
        self.prov.check(FakeJob(), [e])
        self.assertEqual("unchecked", self.prov.label(e)["kind"])

    def test_githubs_hourly_limit_stops_the_check_and_leaves_the_rest_not_checked(self):
        a, b = self.own("ponytail", MINE), self.own("impeccable")
        self.net.directory["ponytail"] = [hit("dietrichgebert/ponytail", "ponytail")]
        self.net.limited = True
        job = FakeJob()
        self.prov.check(job, [a, b])
        self.assertEqual(["unchecked", "unchecked"], [self.prov.label(a)["kind"], self.prov.label(b)["kind"]])
        self.assertNotIn("search:impeccable", self.net.asked)
        self.assertIn("hourly limit", job.steps[-1])

    def test_after_githubs_limit_nothing_is_sent_until_it_resets(self):
        e = self.own("ponytail", MINE)
        self.net.directory["ponytail"] = [hit("dietrichgebert/ponytail", "ponytail")]
        self.net.trees["dietrichgebert/ponytail"] = ["skills/ponytail/SKILL.md"]
        self.net.files["dietrichgebert/ponytail/skills/ponytail/SKILL.md"] = MINE
        self.net.limited = True
        first = self.prov.check(FakeJob(), [e])
        self.assertTrue(first["wait_until"])
        sent = len(self.net.asked)
        self.net.limited = False
        for again in (False, True):
            result = self.prov.check(FakeJob(), [e], again)
            self.assertEqual(first["wait_until"], result["wait_until"])
        self.assertEqual(sent, len(self.net.asked))
        self.prov.waiting_until = 0.0
        self.assertIsNone(self.prov.check(FakeJob(), [e])["wait_until"])
        self.assertEqual("probably", self.prov.label(e)["kind"])

    def test_check_again_spends_githubs_reads_on_skills_not_checked_yet_first(self):
        known, waiting = self.own("impeccable", OTHER), self.own("ponytail", MINE)
        self.net.directory["impeccable"] = [hit("pbakaus/impeccable", "impeccable")]
        self.net.trees["pbakaus/impeccable"] = ["skills/impeccable/SKILL.md"]
        self.net.files["pbakaus/impeccable/skills/impeccable/SKILL.md"] = OTHER
        self.prov.check(FakeJob(), [known])
        self.assertEqual("probably", self.prov.label(known)["kind"])
        self.net.directory["ponytail"] = [hit("dietrichgebert/ponytail", "ponytail")]
        self.net.trees["dietrichgebert/ponytail"] = ["skills/ponytail/SKILL.md"]
        self.net.files["dietrichgebert/ponytail/skills/ponytail/SKILL.md"] = MINE
        self.net.reads_left = 1
        self.prov.check(FakeJob(), [known, waiting], again=True)
        self.assertEqual("probably", self.prov.label(waiting)["kind"])
        self.assertEqual("probably", self.prov.label(known)["kind"])

    def test_a_failed_search_leaves_it_not_checked(self):
        e = self.own("ponytail", MINE)

        def down(query, limit=40):
            raise Unreachable("no network")
        self.prov.lookup = Lookup(search=down, tree=self.net.tree, text=self.net.text)
        self.prov.check(FakeJob(), [e])
        self.assertEqual("unchecked", self.prov.label(e)["kind"])

    def test_offline_mode_sends_nothing(self):
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.addCleanup(os.environ.pop, "SKILLCHECK_OFFLINE", None)
        self.prov.check(FakeJob(), [self.own("ponytail", MINE)])
        self.assertEqual([], self.net.asked)

    def test_only_skills_no_local_record_explains_are_looked_up(self):
        e = self.own("humanizer")
        git_repo(Path(e["path"]), "https://github.com/blader/humanizer")
        self.prov.check(FakeJob(), [e, self.entry(self.root / "x", via="plugin", plugin="design")])
        self.assertEqual([], self.net.asked)

    def test_identical_copies_in_several_projects_are_looked_up_once(self):
        a = self.entry(skill(self.root / "p1" / ".claude" / "skills" / "ponytail"), via="project")
        b = self.entry(skill(self.root / "p2" / ".claude" / "skills" / "ponytail"), via="project")
        result = self.prov.check(FakeJob(), [a, b])
        self.assertEqual(["search:ponytail"], self.net.asked)
        self.assertEqual(["made", "made"], [self.prov.label(a)["kind"], self.prov.label(b)["kind"]])
        self.assertEqual({"checked": 2, "left": 0, "wait_until": None}, result)

    def test_a_repo_listed_for_several_skills_is_read_once_per_check(self):
        a, b = self.own("tdd", MINE), self.own("grill", MINE)
        self.net.directory["tdd"] = [hit("mattpocock/skills", "tdd")]
        self.net.directory["grill"] = [hit("mattpocock/skills", "grill")]
        self.net.trees["mattpocock/skills"] = ["skills/tdd/SKILL.md", "skills/grill/SKILL.md"]
        self.net.files["mattpocock/skills/skills/tdd/SKILL.md"] = OTHER
        self.net.files["mattpocock/skills/skills/grill/SKILL.md"] = OTHER
        self.prov.check(FakeJob(), [a, b])
        self.assertEqual(1, self.net.asked.count("tree:mattpocock/skills"))

    # ------------------------------------------------------------------ set by hand
    def test_a_label_set_by_hand_wins_and_survives_a_new_check(self):
        e = self.own("ponytail", MINE)
        self.net.directory["ponytail"] = [hit("dietrichgebert/ponytail", "ponytail")]
        self.net.trees["dietrichgebert/ponytail"] = ["skills/ponytail/SKILL.md"]
        self.net.files["dietrichgebert/ponytail/skills/ponytail/SKILL.md"] = MINE
        self.prov.set_by_hand(e["ref"], "made", "")
        self.prov.check(FakeJob(), [e], again=True)
        made = self.prov.label(e)
        self.assertEqual(("made", True), (made["kind"], made["by_hand"]))
        self.prov.clear_by_hand(e["ref"])
        self.assertEqual("unchecked", self.prov.label(e)["kind"])

    def test_check_again_refreshes_an_earlier_lookup(self):
        e = self.own("ponytail", MINE)
        self.prov.check(FakeJob(), [e])
        self.assertEqual("made", self.prov.label(e)["kind"])
        self.net.directory["ponytail"] = [hit("dietrichgebert/ponytail", "ponytail")]
        self.net.trees["dietrichgebert/ponytail"] = ["skills/ponytail/SKILL.md"]
        self.net.files["dietrichgebert/ponytail/skills/ponytail/SKILL.md"] = MINE
        self.prov.check(FakeJob(), [e])
        self.assertEqual("made", self.prov.label(e)["kind"])          # a plain check skips what it already knows
        self.prov.check(FakeJob(), [e], again=True)
        self.assertEqual("probably", self.prov.label(e)["kind"])

    def test_a_hand_set_kind_is_checked(self):
        with self.assertRaises(Exception):
            self.prov.set_by_hand("local:x", "stolen", "")


class ServiceWiringTest(unittest.TestCase):
    setUp = ProvenanceTest.setUp

    def test_the_skills_page_gets_a_label_for_each_skill_and_can_set_one_by_hand(self) -> None:
        from skillcheck.service.api import Service
        from skillcheck.service.protocol import Channel
        from test_packs import Sink
        humanizer = skill(self.skills / "humanizer")
        git_repo(humanizer, "https://github.com/blader/humanizer")
        skill(self.skills / "mine")
        service = Service(Channel(Sink()), home=self.root / "svc", makers=[], claude_home=self.home)
        self.addCleanup(service.store.close)
        handlers = service.handlers()
        made = {s["name"]: s["made"] for s in handlers["skills.inventory"]({})["skills"]}
        self.assertEqual(("downloaded", "unchecked"), (made["humanizer"]["kind"], made["mine"]["kind"]))
        ref = next(s["ref"] for s in handlers["skills.inventory"]({})["skills"] if s["name"] == "mine")
        handlers["skills.set_source"]({"ref": ref, "kind": "made"})
        mine = next(s for s in handlers["skills.inventory"]({})["skills"] if s["name"] == "mine")
        self.assertEqual(("made", True), (mine["made"]["kind"], mine["made"]["by_hand"]))
        with self.assertRaises(Exception):
            handlers["skills.set_source"]({"ref": ref, "kind": "made", "source": 5})


if __name__ == "__main__":
    unittest.main()
