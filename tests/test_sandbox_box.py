"""The sealed box's promises, checked on the exact Docker commands it gives: nothing of this machine goes in, nothing
gets out except to Claude, the key stays outside, and nothing is left behind. No test starts a container."""
import base64
import contextlib
import io
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from skillcheck.runner import ProcResult
from skillcheck.sandbox import box, entry

KEY = "real-key-never-on-a-command-line"
JOB = box.BoxJob(command=["waza", "run"], files={"skill/SKILL.md": b"hello"}, outputs=["results.json"])


def reply(**extra) -> str:
    outputs = {"results.json": base64.b64encode(b'{"ok": true}').decode()}
    return json.dumps({"rc": 0, "timed_out": False, "outputs": outputs, **extra}) + "\n"


def account(calls: int, spent: float, unsettled: float = 0.0, stopped: str = "") -> dict:
    return {"calls": calls, "spent_usd": spent, "unsettled_usd": unsettled, "stopped": stopped}


class FakeRelay:
    """Prints what it is told to, then stays up until its stdin closes, as the real one does. `last` is printed on
    the way out, and `dies` makes it end by itself."""

    def __init__(self, says: list[dict], last: list[dict], dies: bool) -> None:
        self.closed, self.heard, relay = threading.Event(), b"", self

        class Stdin(io.BytesIO):
            def close(self) -> None:
                relay.heard = relay.heard or self.getvalue()
                relay.closed.set()
                super().close()

        self.stdin = Stdin()
        self.stdout = self._lines(says, last, dies)

    def _lines(self, says, last, dies):
        yield from (json.dumps(e).encode() + b"\n" for e in says)
        if not dies:
            self.closed.wait(10)
            yield from (json.dumps(e).encode() + b"\n" for e in last)

    def wait(self, timeout=None):
        return 0


class BoxTest(unittest.TestCase):
    """Replaces Docker with a recorder. `relay_says` is what the relay prints; `work` is what the work run returns."""

    def setUp(self):
        self.commands: list[list[str]] = []
        self.relay_says = [{"ready": True}, account(1, 0.02)]
        self.relay_last: list[dict] = []
        self.relay_dies = False
        self.work = ProcResult(0, reply(), "log", 1.0)
        self.fail_on = ""
        self.docker_version = "29.10.1 linux"
        self.work_input = ""
        self.work_options: dict = {}
        for name, fake in (("run", self._run), ("stream", self._stream), ("conversation", self._conversation),
                           ("which", lambda _name: "docker")):
            patch = mock.patch.object(box, name, fake)
            patch.start()
            self.addCleanup(patch.stop)

    def _run(self, cmd, timeout=0):
        self.commands.append(cmd)
        if cmd[1] == "version":
            return ProcResult(0, self.docker_version, "", 0.0)
        failed = self.fail_on and self.fail_on in " ".join(cmd)
        return ProcResult(1 if failed else 0, "", "boom" if failed else "", 0.0)

    def _stream(self, cmd, *, input_text="", cancel=None, **options):
        self.commands.append(cmd)
        self.work_input, self.work_options = input_text, options
        result = self.work(cancel) if callable(self.work) else self.work
        time.sleep(0.05)                     # lets the relay's events arrive first, as they do in a real run
        return result

    @contextlib.contextmanager
    def _conversation(self, cmd):
        self.commands.append(cmd)
        self.relay = FakeRelay(self.relay_says, self.relay_last, self.relay_dies)
        try:
            yield self.relay
        finally:
            self.relay.closed.set()

    def go(self, **options):
        return box.run_job(JOB, **{"key": KEY, "limit_usd": 2.0, **options})

    def command(self, *words: str) -> list[str]:
        return next(c for c in self.commands if c[1:1 + len(words)] == list(words))

    def assert_nothing_left(self):
        removed = [c[-1] for c in self.commands if c[1:3] in (["rm", "--force"], ["network", "rm"])]
        made = [c[c.index("--name") + 1] for c in self.commands if "--name" in c]
        networks = [c[-1] for c in self.commands if c[1:3] == ["network", "create"]]
        self.assertEqual(sorted(removed), sorted(made + networks))

    def test_a_run_returns_its_results_and_what_it_cost(self):
        heard = []
        result = self.go(on_call=lambda calls, spent: heard.append((calls, spent)))
        self.assertEqual((result.rc, result.files), (0, {"results.json": b'{"ok": true}'}))
        self.assertEqual((result.calls, result.spent_usd, heard), (1, 0.02, [(1, 0.02)]))
        self.assert_nothing_left()

    def test_each_call_the_relay_sees_keeps_a_quiet_run_from_counting_as_silent(self):
        # claude plugin eval prints nothing until it ends; a paid run was killed as "silent" at $1.09 while calling.
        # The wall clock can read the same twice (it ticks every 1-16 ms on Windows), so a call heard at once after
        # the start may carry the start's own reading: "at or after the start" is what proves it was heard, since
        # nothing heard leaves 0.
        seen: list[float] = []

        def work(_cancel):
            alive = self.work_options["alive"]
            for _ in range(40):
                if alive() >= before:
                    break
                time.sleep(0.05)
            seen.append(alive())
            return ProcResult(0, reply(), "log", 1.0)

        self.work = work
        before = time.time()
        self.go()
        self.assertGreaterEqual(seen[0], before)

    def test_no_container_shares_a_folder_a_port_or_extra_privileges_with_this_machine(self):
        self.go()
        containers = [self.command("run"), self.command("create")]
        for cmd in containers:
            text = " ".join(cmd)
            for banned in ("--volume", "-v", "--mount", "--publish", "-p", "--privileged", "--device", "--cap-add",
                           "--add-host", "--env-file"):
                self.assertNotIn(banned, cmd)
            for needed in ("--read-only", "--cap-drop ALL", "--security-opt no-new-privileges", "--user 10001:10001",
                           "--pids-limit 512", "--pull never", "--rm", "--log-driver none"):
                self.assertIn(needed, text)
        work = " ".join(self.command("run"))
        self.assertIn("--cpus 2 --memory 4g --memory-swap 4g", work)
        self.assertNotIn("docker.sock", work)

    def test_the_work_container_is_only_on_the_private_network(self):
        self.go()
        made = self.command("network", "create")
        self.assertIn("--internal", made)
        self.assertIn("com.docker.network.bridge.gateway_mode_ipv4=isolated", made)
        work = self.command("run")
        self.assertEqual([work[i + 1] for i, w in enumerate(work) if w == "--network"], [made[-1]])
        joined = [c for c in self.commands if c[1:3] == ["network", "connect"]]
        self.assertEqual([c[-2:] for c in joined], [["bridge", f"{made[-1]}-relay"]])

    def test_the_key_reaches_only_the_relay_and_only_through_its_stdin(self):
        self.go()
        self.assertEqual(json.loads(self.relay.heard)["key"], KEY)
        self.assertNotIn(KEY, json.dumps(self.commands))
        self.assertNotIn(KEY, self.work_input)

    def test_a_practice_run_needs_no_key_and_its_relay_has_no_internet(self):
        self.go(key="", practice=True)
        self.assertFalse([c for c in self.commands if c[1:3] == ["network", "connect"]])
        self.assertTrue(json.loads(self.relay.heard)["replay"])
        with self.assertRaisesRegex(box.BoxError, "key"):
            self.go(key="")

    def test_nothing_is_left_behind_whatever_goes_wrong(self):
        cases = {
            "network": {"fail_on": "network connect"},
            "relay never ready": {"relay_says": []},
            "tool crashed": {"work": ProcResult(125, "", "no such image", 0.1)},
            "not our answer": {"work": ProcResult(0, "hello\n", "", 0.1)},
            "silent": {"work": ProcResult(-1, "", "", 0.1, stalled=True)},
            "an answer from a run that was killed": {"work": ProcResult(-1, reply(), "", 0.1, timed_out=True)},
            "an answer from a starter that crashed": {"work": ProcResult(137, reply(), "", 0.1)},
        }
        for name, change in cases.items():
            with self.subTest(name):
                self.commands = []
                with mock.patch.multiple(self, **change), self.assertRaises(box.BoxError):
                    self.go()
                self.assert_nothing_left()

    def test_cancelling_ends_the_run_and_clears_up(self):
        cancel = threading.Event()

        def work(over):
            cancel.set()
            self.assertTrue(over.wait(5))    # the cancel reaches the container's own stop signal
            return ProcResult(-1, "", "", 0.1, cancelled=True)

        self.work = work
        with self.assertRaisesRegex(box.BoxError, "Cancelled"):
            self.go(cancel=cancel)
        self.assert_nothing_left()

    def test_reaching_the_spending_limit_ends_the_run_and_says_so(self):
        self.relay_says[1]["stopped"] = "the $2.00 spending limit was reached"

        def work(over):
            self.assertTrue(over.wait(5))
            return ProcResult(-1, "", "", 0.1, cancelled=True)

        self.work = work
        result = self.go()
        self.assertIn("spending limit", result.stopped)
        self.assertEqual((result.rc, result.files), (-1, {}))

    def test_a_call_still_running_when_the_run_ends_is_on_the_bill(self):
        self.relay_last = [account(2, 0.05, unsettled=0.6)]
        result = self.go()
        self.assertEqual((result.calls, result.spent_usd, result.unsettled_usd), (2, 0.05, 0.6))

    def test_a_cancelled_or_failed_run_still_says_what_it_cost(self):
        self.work = ProcResult(1, "", "crashed", 0.1)
        self.relay_last = [account(2, 0.05, unsettled=0.6)]
        with self.assertRaisesRegex(box.BoxError, r"\$0\.05.*up to \$0\.60") as caught:
            self.go()
        self.assertEqual(caught.exception.cost_usd, 0.05)      # kept as a number too, for the app's cost column

    def test_a_tool_that_ran_out_of_time_is_said_to_have_not_blamed_on_its_results(self):
        self.work = ProcResult(0, reply(timed_out=True, rc=-1), "", 1.0)
        with self.assertRaisesRegex(box.BoxError, "ran out of time"):
            self.go()

    def test_a_relay_that_dies_stops_the_run_since_spending_is_no_longer_watched(self):
        self.relay_dies = True

        def work(over):
            self.assertTrue(over.wait(5))
            return ProcResult(-1, "", "", 0.1, cancelled=True)

        self.work = work
        self.assertIn("relay", self.go().stopped)

    def test_a_flood_of_refusals_is_not_all_kept(self):
        self.relay_says = [{"ready": True}, *({"refused": "x"} for _ in range(5000))]
        self.assertLessEqual(len(self.go().refused), 50)

    def test_the_judges_model_is_passed_to_the_relay(self):
        self.relay_says = [{"ready": True}, account(1, 0.01)]
        self.go(judge_model="claude-haiku-5-5")
        self.assertEqual("claude-haiku-5-5", json.loads(self.relay.heard)["judge_model"])

    def test_what_the_ai_was_given_comes_from_the_relay_not_the_box(self):
        self.relay_says = [{"ready": True}, {**account(4, 0.02), "with": [0, 1], "without": [1],
                                             "spent_with": 0.012, "spent_without": 0.005}]
        result = self.go(watch="Base directory for this skill: /tmp/work/skills/x", prompts=["Do 1", "Do 2"])
        self.assertEqual((result.seen_with, result.seen_without), ({0, 1}, {1}))
        self.assertEqual((result.spent_with_usd, result.spent_without_usd), (0.012, 0.005))
        told = json.loads(self.relay.heard)
        self.assertEqual("", told["judge_model"])
        self.assertEqual((told["watch"], told["prompts"]),
                         ("Base directory for this skill: /tmp/work/skills/x", ["Do 1", "Do 2"]))

    def test_only_one_run_at_a_time_so_the_machine_is_never_swamped(self):
        running, most = [], []

        def work(cancel):
            running.append(1)
            most.append(len(running))
            time.sleep(0.1)
            running.pop()
            return ProcResult(0, reply(), "log", 1.0)

        self.work = work
        threads = [threading.Thread(target=self.go) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(20)
        self.assertEqual(most, [1, 1, 1])

    def test_a_run_cancelled_while_it_waits_its_turn_never_starts(self):
        cancel = threading.Event()
        cancel.set()
        with box._ONE, self.assertRaisesRegex(box.BoxError, "Cancelled before"):
            self.go(cancel=cancel)
        self.assertFalse([c for c in self.commands if "create" in c])

    def test_docker_too_old_to_seal_the_network_is_refused(self):
        # Older versions leave the private network an address on this machine, and may ignore the switch silently.
        for version, fine in (("27.5.1 linux", False), ("28.0.0 linux", True), ("29.1.0 windows", False), ("", False)):
            with self.subTest(version):
                self.docker_version, self.commands = version, []
                self.assertEqual(box.available()[0], fine)
                if not fine:
                    with self.assertRaises(box.BoxError):
                        self.go()
                    self.assertFalse([c for c in self.commands if c[1] in ("run", "create", "network")])

    def test_only_results_that_were_asked_for_come_back(self):
        good = base64.b64encode(b"x").decode()
        for outputs in ({"../../evil.exe": good}, {"results.json": "not base64!"}, {"results.json": 7}, "text", None):
            with self.subTest(outputs):
                self.work = ProcResult(0, reply(outputs=outputs), "", 0.1)
                self.assertEqual(self.go().files, {})
        with mock.patch.object(box, "MAX_FILE", 3):
            self.work = ProcResult(0, reply(), "", 0.1)
            self.assertEqual(self.go().files, {})

    def test_the_amount_a_run_may_print_is_limited(self):
        self.go()
        self.assertEqual(self.work_options["max_output"], box.MAX_PRINTED)

    def test_clearing_up_after_a_crash_never_touches_a_run_in_progress_or_other_containers(self):
        box.sweep()
        self.assertIn("prune", self.commands[-1])
        for cmd in self.commands:
            self.assertIn(f"label={box.LABEL}", cmd)
            self.assertNotIn("rm", cmd)

    def test_a_run_whose_skillcheck_died_is_ended_but_not_one_that_is_still_alive(self):
        def docker(cmd, timeout=0):
            self.commands.append(cmd)
            return ProcResult(0, f"aaa 111\nbbb {os.getpid()}\nccc \n" if cmd[1] == "ps" else "", "", 0.0)

        with mock.patch.object(box, "run", docker), \
                mock.patch.object(box, "_is_running", lambda pid: pid == os.getpid()):
            box.sweep()
        self.assertEqual([c[-1] for c in self.commands if c[1] == "rm"], ["aaa"])

    def test_every_container_names_the_skillcheck_it_belongs_to(self):
        self.go()
        for cmd in (self.command("run"), self.command("create")):
            self.assertIn(f"{box.OWNER}={os.getpid()}", cmd)

    def test_this_very_process_counts_as_running_and_a_made_up_one_does_not(self):
        self.assertTrue(box._is_running(os.getpid()))
        self.assertFalse(box._is_running(2 ** 31 - 4))


class FolderTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "skill"
        (self.folder / "refs").mkdir(parents=True)
        (self.folder / "SKILL.md").write_bytes(b"a")
        (self.folder / "refs" / "x.md").write_bytes(b"b")

    def test_files_keep_their_places_and_git_history_stays_out(self):
        (self.folder / ".git").mkdir()
        (self.folder / ".git" / "config").write_bytes(b"c")
        self.assertEqual(box.folder_files(self.folder, "skill"), {"skill/SKILL.md": b"a", "skill/refs/x.md": b"b"})

    def test_a_link_is_refused_because_it_could_bring_in_any_file_on_this_machine(self):
        with mock.patch.object(box, "is_link", lambda p: p.name == "refs"):
            with self.assertRaisesRegex(box.BoxError, "link"):
                box.folder_files(self.folder, "skill")

    def test_a_huge_skill_is_refused(self):
        with mock.patch.object(box, "MAX_INPUT", 1), self.assertRaisesRegex(box.BoxError, "too large"):
            box.folder_files(self.folder, "skill")


class ImageTest(unittest.TestCase):
    def test_a_changed_recipe_never_runs_from_an_old_build(self):
        before = box.image_tag()
        with tempfile.TemporaryDirectory() as tmp:
            for name in box.RECIPE:
                (Path(tmp) / name).write_bytes((box.FOLDER / name).read_bytes())
            with mock.patch.object(box, "FOLDER", Path(tmp)):
                self.assertEqual(box.image_tag(), before)
                (Path(tmp) / "relay.py").write_bytes(b"changed")
                self.assertNotEqual(box.image_tag(), before)

    def test_building_removes_older_builds_and_nothing_else(self):
        removed = []

        def run(cmd, timeout=0):
            if cmd[1:3] == ["image", "rm"]:
                removed.append(cmd[-1])
            return ProcResult(0, f"skillcheck-box:old\n{box.image_tag()}\n", "", 0.0)

        with mock.patch.multiple(box, run=run, which=lambda _name: "docker",
                                 stream=lambda *_a, **_k: ProcResult(0, "", "", 0.0)):
            box.build()
        self.assertEqual(removed, ["skillcheck-box:old"])

    def test_everything_downloaded_into_the_box_is_pinned(self):
        lines = (box.FOLDER / "Dockerfile").read_text(encoding="utf-8").replace("\\\n", " ").splitlines()
        for line in lines:
            if line.startswith("FROM "):
                self.assertRegex(line, r"@sha256:[0-9a-f]{64}")
            if line.startswith("ADD "):
                self.assertRegex(line, r"sha256:[0-9a-f]{64}|\.git#[0-9a-f]{40}|\.tgz ")
            if "apt-get install" in line:
                # Debian's archive as it stood on one date, so every package it pulls in is fixed too; apt still
                # checks Debian's signatures.
                self.assertIn("snapshot.debian.org/archive/debian/2", line)
                self.assertNotIn("deb.debian.org", line)
                words = line.split("apt-get install")[1].split("&&")[0].split()
                for package in [w for w in words if not w.startswith("-")]:
                    self.assertRegex(package, r"^[a-z0-9.+-]+=\S+$", "installed without an exact version")
        self.assertIn("sha512sum -c", "\n".join(lines))
        self.assertIn("apt-get install", "\n".join(lines), "Claude Code's plugin eval needs git in the box")


class EntryTest(unittest.TestCase):
    def test_results_are_the_newest_match_and_never_anything_huge(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(entry, "WORK", Path(tmp)):
            for age, name in ((200, "a"), (100, "b")):
                (Path(tmp) / name).mkdir()
                report = Path(tmp) / name / "report.json"
                report.write_bytes(name.encode())
                os.utime(report, (time.time() - age,) * 2)
            self.assertEqual(entry.collect(["*/report.json", "gone.json"]),
                             {"*/report.json": base64.b64encode(b"b").decode()})
            with mock.patch.object(entry, "MAX_OUTPUT", 0):
                self.assertEqual(entry.collect(["*/report.json"]), {})
