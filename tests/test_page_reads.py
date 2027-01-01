"""Page requests that arrive together share one read of Claude Code's files, and never show what was there before a
change. Against a fake home; never the real one."""
from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from skillcheck.runner import remove_tree
from skillcheck.service import page_reads
from skillcheck.service.api import Service
from skillcheck.service.page_reads import PageReads
from skillcheck.service.protocol import Channel, Server
from skillcheck.service.skill_inventory import SkillInventory
from skillcheck.shared_reads import Reads, shared, within


class Replies:
    """The app's end of stdout."""

    def __init__(self) -> None:
        self.got: dict[int, dict] = {}
        self.news = threading.Condition()

    def write(self, text: str) -> None:
        msg = json.loads(text)
        with self.news:
            if "id" in msg:
                self.got[msg["id"]] = msg
            self.news.notify_all()

    def flush(self) -> None:
        pass

    def wait(self, *ids: int) -> list:
        with self.news:
            if not self.news.wait_for(lambda: all(i in self.got for i in ids), timeout=30):
                raise AssertionError(f"no reply to {[i for i in ids if i not in self.got]}")
        return [self.got[i].get("result", self.got[i].get("error")) for i in ids]


class SharedReads(unittest.TestCase):
    def setUp(self) -> None:
        self.calls = 0

        @shared
        def count(name: str) -> str:
            self.calls += 1
            if name == "broken":
                raise ValueError("no such thing")
            return f"{name} {self.calls}"
        self.count = count

    def test_nothing_is_remembered_outside_a_burst(self):
        self.assertEqual([self.count("a"), self.count("a")], ["a 1", "a 2"])

    def test_a_burst_reads_each_thing_once(self):
        reads = Reads()
        with within(reads):
            self.assertEqual([self.count("a"), self.count("a"), self.count("b")], ["a 1", "a 1", "b 2"])

    def test_a_caller_waits_for_a_read_already_under_way(self):
        begun, go, got = threading.Event(), threading.Event(), []

        @shared
        def slow() -> str:
            self.calls += 1
            begun.set()
            go.wait(10)
            return "done"
        reads = Reads()

        def ask() -> None:
            with within(reads):
                got.append(slow())
        threads = [threading.Thread(target=ask) for _ in range(4)]
        threads[0].start()
        begun.wait(10)
        for t in threads[1:]:
            t.start()
        go.set()
        for t in threads:
            t.join(10)
        self.assertEqual((got, self.calls), (["done"] * 4, 1))

    def test_every_caller_gets_the_same_failure(self):
        with within(Reads()):
            for _ in range(2):
                with self.assertRaises(ValueError):
                    self.count("broken")
        self.assertEqual(self.calls, 1)


class Bursts(unittest.TestCase):
    """Which requests share, through the same server the app talks to."""

    def setUp(self) -> None:
        self.now, self.value = 100.0, "old"
        self.replies = Replies()
        self.channel = Channel(self.replies)
        self.pages = PageReads(clock=lambda: self.now)
        self.channel.before_event = self.pages.on_event

        @shared
        def read() -> str:
            return self.value
        self.read = read
        self.server = Server(self.channel, {
            "skills.list": lambda p: read(), "hooks.list": lambda p: read(), "jobs.list": lambda p: [],
            "memory.save": lambda p: setattr(self, "value", "new"), "skills.get": lambda p: read()}, pages=self.pages)
        self.addCleanup(self.server._pool.shutdown)
        self.id = 0

    def ask(self, method) -> object:
        self.id += 1
        self.server.handle_line(json.dumps({"id": self.id, "method": method}))
        return self.replies.wait(self.id)[0]

    def test_pages_asked_for_together_share(self):
        self.ask("skills.list")
        self.value = "changed by another program a moment ago"
        self.ask("jobs.list")
        self.assertEqual(self.ask("hooks.list"), "old")

    def test_a_page_asked_for_after_a_change_shows_it(self):
        self.assertEqual(self.ask("skills.list"), "old")
        self.ask("memory.save")
        self.assertEqual(self.ask("skills.list"), "new")

    def test_an_event_that_says_something_changed_ends_the_sharing(self):
        for event in ("skill.changed", "servers.changed", "job.finished", "check.created", "some.later.event"):
            self.value = "old"
            self.channel.event("job.finished")
            self.assertEqual(self.ask("skills.list"), "old")
            self.value = "new"
            self.channel.event(event)
            self.assertEqual(self.ask("skills.list"), "new", event)

    def test_a_page_still_waiting_its_turn_shows_a_change_made_meanwhile(self):
        for announce in (lambda: self.channel.event("skill.changed"), lambda: self.ask("memory.save")):
            self.value = "old"
            self.pages.forget()
            self.ask("skills.list")
            waiting = self.pages.arrived("hooks.list")      # asked for with the first, not begun yet
            self.value = "new"
            announce()
            self.assertEqual(self.pages.answer("hooks.list", waiting, self.read), "new")

    def test_a_change_reaches_every_burst_still_being_answered(self):
        self.ask("skills.list")
        older = self.pages.arrived("hooks.list")
        self.now += page_reads.TOGETHER_S + 0.1
        self.ask("skills.list")                             # a later burst has begun
        self.value = "new"
        self.channel.event("job.finished")
        self.assertEqual(self.pages.answer("hooks.list", older, self.read), "new")

    def test_progress_of_a_job_does_not_end_it(self):
        self.ask("skills.list")
        self.value = "new"
        self.channel.event("job.progress")
        self.assertEqual(self.ask("hooks.list"), "old")

    def test_a_later_request_reads_afresh(self):
        self.ask("skills.list")
        self.value = "new"
        self.now += page_reads.TOGETHER_S + 0.1
        self.assertEqual(self.ask("skills.list"), "new")

    def test_other_requests_never_share(self):
        self.ask("skills.list")
        self.value = "new"
        self.assertEqual(self.ask("skills.get"), "new")

    def test_a_malformed_request_is_answered_and_leaves_the_rest_working(self):
        self.assertEqual(self.ask(["skills.list"])["type"], "unknown_method")
        self.assertEqual(self.ask("skills.list"), "old")
        self.assertFalse(self.pages.busy())


class BackgroundWork(unittest.TestCase):
    def setUp(self) -> None:
        self.pages = PageReads()

    def waiter(self, cancelled=lambda: False) -> threading.Thread:
        t = threading.Thread(target=self.pages.wait, args=(cancelled,), daemon=True)
        t.start()
        return t

    def test_it_waits_for_every_page_asked_for_even_one_that_fails(self):
        first, second = self.pages.arrived("skills.list"), self.pages.arrived("hooks.list")
        t = self.waiter()
        self.pages.answer("skills.list", first, lambda: None)
        t.join(0.4)
        self.assertTrue(t.is_alive())
        with self.assertRaises(ZeroDivisionError):
            self.pages.answer("hooks.list", second, lambda: 1 / 0)
        t.join(5)
        self.assertFalse(t.is_alive())

    def test_stopping_the_job_ends_the_wait(self):
        self.pages.arrived("skills.list")
        t = self.waiter(cancelled=lambda: True)
        t.join(5)
        self.assertFalse(t.is_alive())

    def test_pages_that_never_end_hold_it_only_so_long(self):
        self.pages.arrived("skills.list")
        with mock.patch.object(page_reads, "LONGEST_WAIT_S", 0.1):
            t = self.waiter()
            t.join(5)
        self.assertFalse(t.is_alive())


class TheApp(unittest.TestCase):
    """The real pages, in a fake home."""

    OPENING = [("skills.list", {}), ("skills.inventory", {}), ("parts.list", {"kind": "agents"}),
               ("parts.list", {"kind": "commands"}), ("hooks.list", {}), ("memory.list", {}),
               ("permissions.list", {}), ("plugins.list", {}), ("servers.list", {}), ("setup.view", {}),
               ("projects.list", {}), ("usage.summary", {})]

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-pages-"))
        self.addCleanup(remove_tree, self.tmp)
        home, project = self.tmp / "home", self.tmp / "work" / "alpha"
        (project / ".claude" / "skills" / "deploy").mkdir(parents=True)
        (project / ".claude" / "skills" / "deploy" / "SKILL.md").write_text(
            "---\nname: deploy\ndescription: Ships it\n---\nGo.\n", encoding="utf-8")
        (home / ".claude" / "skills" / "tidy").mkdir(parents=True)
        (home / ".claude" / "skills" / "tidy" / "SKILL.md").write_text(
            "---\nname: tidy\ndescription: Tidies\n---\nGo.\n", encoding="utf-8")
        self.rules = home / ".claude" / "CLAUDE.md"
        self.rules.write_text("# Rules\n", encoding="utf-8")
        (home / ".claude" / "settings.json").write_text(json.dumps({"hooks": {"Stop": [
            {"hooks": [{"type": "command", "command": "echo done"}]}]}}), encoding="utf-8")
        (home / ".claude.json").write_text(json.dumps({"projects": {str(project): {}}, "mcpServers": {
            "local": {"command": "node", "args": ["s.js"]}}}), encoding="utf-8")
        self.replies = Replies()
        channel = Channel(self.replies)
        self.service = Service(channel, home=self.tmp / "app", claude_home=home)
        self.addCleanup(self.service.store.close)
        self.service.settings.update({"hook_explain_auto": False})
        self.server = Server(channel, self.service.handlers(), pages=self.service.pages)
        self.addCleanup(self.server._pool.shutdown)
        self.id = 0

    def send(self, method: str, params: dict | None = None) -> int:
        self.id += 1
        self.server.handle_line(json.dumps({"id": self.id, "method": method, "params": params or {}}))
        return self.id

    def test_every_method_named_exists(self):
        self.assertEqual((page_reads.PAGES | page_reads.HARMLESS) - set(self.service.handlers()), set())

    def test_opening_lists_the_skills_once_and_answers_as_each_page_alone_would(self):
        handlers = self.service.handlers()
        alone = [json.loads(json.dumps(handlers[m](p), default=str)) for m, p in self.OPENING]
        built = mock.Mock(side_effect=SkillInventory._board, autospec=True)
        with mock.patch.object(SkillInventory, "_board", lambda inv: built(inv)):
            together = self.replies.wait(*[self.send(m, p) for m, p in self.OPENING])
        self.assertEqual(built.call_count, 1)       # the skills page and the setup page both need the list
        for (method, _), a, t in zip(self.OPENING, alone, together):
            self.assertEqual(t, a, method)

    def test_a_saved_file_shows_at_once(self):
        listed = self.replies.wait(self.send("memory.list"))[0]["items"]
        rules = next(i for i in listed if i["file"] == str(self.rules))
        got = self.replies.wait(self.send("memory.get", {"file": rules["file"]}))[0]
        self.replies.wait(self.send("memory.save", {"file": rules["file"], "version": got["version"],
                                                    "text": "# Rules\n" + "More.\n" * 50}))
        after = self.replies.wait(self.send("memory.list"))[0]["items"]
        self.assertGreater(next(i for i in after if i["file"] == rules["file"])["tokens"], rules["tokens"])

    def test_a_switch_flipped_during_a_burst_is_not_logged_as_flipped_back(self):
        """Listing the skills logs switches changed elsewhere, so it must compare with the file as it is now."""
        settings = self.rules.parent / "settings.json"
        pages, handlers, log = self.service.pages, self.service.handlers(), self.service.switches.log
        reads = pages.arrived("skills.inventory")
        pages.answer("skills.list", pages.arrived("skills.list"), lambda: handlers["skills.list"]({}))
        data = json.loads(settings.read_text(encoding="utf-8"))
        settings.write_text(json.dumps({**data, "skillOverrides": {"tidy": "off"}}), encoding="utf-8")
        handlers["skills.list"]({})                         # the change is logged, and not announced yet
        logged = len(log.events())
        pages.answer("skills.inventory", reads, lambda: handlers["skills.inventory"]({}))
        self.assertEqual(len(log.events()), logged)

    def test_a_project_opened_during_a_burst_does_not_look_removed(self):
        """A page still answering from the earlier project list must not log the new project's switches as gone."""
        pages, handlers, log = self.service.pages, self.service.handlers(), self.service.switches.log
        reads = pages.arrived("skills.inventory")
        pages.answer("skills.list", pages.arrived("skills.list"), lambda: handlers["skills.list"]({}))
        beta = self.tmp / "work" / "beta"
        (beta / ".claude").mkdir(parents=True)
        (beta / ".claude" / "settings.json").write_text(json.dumps({"skillOverrides": {"tidy": "off"}}), encoding="utf-8")
        state = self.rules.parent.parent / ".claude.json"
        data = json.loads(state.read_text(encoding="utf-8"))
        state.write_text(json.dumps({**data, "projects": {**data["projects"], str(beta): {}}}), encoding="utf-8")
        handlers["skills.list"]({})
        logged = len(log.events())
        pages.answer("skills.inventory", reads, lambda: handlers["skills.inventory"]({}))
        self.assertEqual(len(log.events()), logged)

    def test_overlapping_setup_pages_keep_their_own_skill_list(self):
        """One view starting must not hand its list to another that began after a change, nor take its place."""
        view, lists = self.service.setup.view, iter([{"skills": [], "listing": None}, {"skills": [], "listing": None}])
        view.sources = {**view.sources, "inventory": lambda: next(lists)}
        seen: dict[str, list] = {"first": [], "second": []}
        second_began, first_read = threading.Event(), threading.Event()

        def start_size(real=view.start_size):
            me = threading.current_thread().name
            if me == "second":
                second_began.set()
                first_read.wait(10)
            else:
                second_began.wait(10)
            seen[me].append(view.inventory())
            first_read.set()
            return real()
        view.start_size = start_size
        threads = [threading.Thread(target=view.view, args=([],), name=n) for n in ("first", "second")]
        for t in threads:
            t.start()
        for t in threads:
            t.join(20)
        self.assertIsNot(seen["first"][0], seen["second"][0])

    def test_looks_for_hooks_to_explain_wait_for_the_page_and_become_one(self):
        explainer, looks = self.service.hook_explainer, []
        explainer.maybe_start = lambda: looks.append(1)
        reads = self.service.pages.arrived("skills.list")
        for _ in range(3):
            explainer.maybe_start_soon()
        time.sleep(0.3)
        self.assertEqual(looks, [])
        self.service.pages.answer("skills.list", reads, lambda: None)
        end = time.monotonic() + 5
        while not looks and time.monotonic() < end:
            time.sleep(0.02)
        time.sleep(0.1)
        self.assertEqual(looks, [1])

    def test_each_part_of_a_token_read_waits_for_the_page(self):
        busy, order = [], []
        self.service._after_pages = lambda job: busy.append(len(order))
        self.service.tokens.scan = lambda job: order.append("tokens") or {}
        self.service.facts.scan = lambda job: order.append("facts") or {}
        self.service.hook_explainer.maybe_start = lambda: order.append("explain")
        self.service._read_logs(None)
        self.assertEqual((busy, order), ([0, 1, 2], ["tokens", "facts", "explain"]))

    def test_a_log_read_waits_for_the_page(self):
        reads = self.service.pages.arrived("skills.list")
        job = self.replies.wait(self.send("usage.scan"))[0]
        self.assertEqual(job["status"], "running")
        time.sleep(0.3)
        self.assertIsNone(self.service.store.get_setting("usage.last_scan"))
        self.service.pages.answer("skills.list", reads, lambda: None)
        self.service.jobs.wait_all(timeout=10)
        self.assertIsNotNone(self.service.store.get_setting("usage.last_scan"))


if __name__ == "__main__":
    unittest.main()
