"""Checks wait for a free slot: "Check N waiting" on a board of hundreds of skills must not start hundreds of
scanner runs at once. A check cancelled while it waits ends as cancelled and leaves no check behind."""
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from skillcheck.models import Report, SkillResult
from skillcheck.runner import remove_tree
from skillcheck.service import checks
from skillcheck.service.api import Service
from skillcheck.service.protocol import Channel


class Sink:
    def write(self, text: str) -> None:
        pass

    def flush(self) -> None:
        pass


class CheckQueueTest(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["SKILLCHECK_OFFLINE"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="skillcheck-queue-"))
        self.addCleanup(remove_tree, self.tmp)
        self.service = Service(Channel(Sink()), home=self.tmp / "home", makers=[])
        self.addCleanup(self.service.store.close)
        src = self.tmp / "src"
        for i in range(4):
            (src / f"s{i}").mkdir(parents=True)
            (src / f"s{i}" / "SKILL.md").write_text(f"---\nname: s{i}\ndescription: d\n---\nBody.\n",
                                                    encoding="utf-8")
        self.skills = self.service.workspace.import_source(str(src))
        self.release = threading.Event()
        self.running = 0
        self.most = 0
        self.lock = threading.Lock()
        self.addCleanup(self.drain)          # runs before the store closes

    def drain(self) -> None:
        self.release.set()
        self.wait_until(lambda: all(j.status != "running" for j in self.service.jobs._jobs.values()))

    def fake_check(self, paths, ctx, mode, workers, emit):
        with self.lock:
            self.running += 1
            self.most = max(self.most, self.running)
        self.release.wait(10)
        with self.lock:
            self.running -= 1
        skill = self.service.workspace.load({"path": paths[0]})
        return Report(mode="single", target=paths[0], generated_at="",
                      results=[SkillResult(skill=skill, verdict="PASS", scores={})])

    def wait_until(self, cond, timeout=10.0) -> None:
        end = time.time() + timeout
        while not cond() and time.time() < end:
            time.sleep(0.02)

    def test_only_a_few_checks_run_at_once_and_the_rest_wait(self):
        with mock.patch.object(checks, "run_check", self.fake_check), \
                mock.patch.object(checks, "write_html", lambda data, path: None):
            jobs = [self.service.checks_start({"skill_id": s["id"]}) for s in self.skills]
            self.wait_until(lambda: self.running == checks.MAX_PARALLEL_CHECKS)
            time.sleep(0.2)
            self.assertEqual(self.running, checks.MAX_PARALLEL_CHECKS)
            waiting = [j for j in self.service.jobs._jobs.values() if "Waiting" in j.progress.get("text", "")]
            self.assertEqual(len(waiting), len(jobs) - checks.MAX_PARALLEL_CHECKS)
            self.release.set()
            self.wait_until(lambda: all(j.status != "running" for j in self.service.jobs._jobs.values()))
        self.assertEqual(self.most, checks.MAX_PARALLEL_CHECKS)
        self.assertEqual({j.status for j in self.service.jobs._jobs.values()}, {"done"})

    def test_a_check_with_ai_or_live_checks_on_gets_the_vault_keys_and_one_with_both_off_never_reads_it(self):
        seen, reads = [], []

        def record(paths, ctx, mode, workers, emit):
            seen.append((ctx.anthropic_key, ctx.openrouter_key))
            return Report(mode="single", target=paths[0], generated_at="",
                          results=[SkillResult(skill=self.service.workspace.load({"path": paths[0]}),
                                               verdict="PASS", scores={})])

        def vault(secret: str):
            def read() -> str:
                reads.append(secret)
                return secret
            return read

        with mock.patch.object(checks, "run_check", record), \
                mock.patch.object(checks, "anthropic_key", vault("sk-vault")), \
                mock.patch.object(checks, "openrouter_key", vault("or-vault")), \
                mock.patch.object(checks, "write_html", lambda data, path: None):
            # Live checks run Claude Code on the skill, so they need the Anthropic key as much as AI checks do.
            for llm, live, skill in ((True, False, self.skills[0]), (False, True, self.skills[1]),
                                     (False, False, self.skills[2])):
                self.service.settings.update({"llm": llm, "live": live})
                self.service.checks_start({"skill_id": skill["id"]})
                self.wait_until(lambda: all(j.status != "running" for j in self.service.jobs._jobs.values()))
        self.assertEqual([("sk-vault", "or-vault"), ("sk-vault", "or-vault"), ("", "")], seen)
        self.assertEqual(["or-vault", "or-vault", "sk-vault", "sk-vault"], sorted(reads))

    def test_a_check_with_live_checks_on_never_starts_docker_agent_runs(self):
        # The re-check after Improve and the continuous workflow are ordinary checks: on 2026-12-18 one Tier 3 run
        # left the machine needing a hard reset, so Docker checkers start only when named.
        from skillcheck import adapters
        from skillcheck.adapters import live
        started = []
        docker_checkers = [live.SkillScanTest, live.SkillEvaluatorT3]
        patches = [mock.patch.object(adapters, "ALL_ADAPTERS", docker_checkers),
                   mock.patch.object(live, "_docker", lambda: True),
                   mock.patch.object(checks, "anthropic_key", lambda: "sk-vault"),
                   mock.patch.object(checks, "openrouter_key", lambda: ""),
                   mock.patch.object(checks, "write_html", lambda data, path: None)]
        for cls in docker_checkers:
            patches += [mock.patch.object(cls, "binary", lambda self: "x"),
                        mock.patch.object(cls, "run", lambda self, skill, ctx, cls=cls: started.append(cls.id))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.service.settings.update({"llm": False, "live": True})
        self.service.checks_start({"skill_id": self.skills[0]["id"]})
        self.wait_until(lambda: all(j.status != "running" for j in self.service.jobs._jobs.values()))
        self.assertEqual([], started)
        reports = list((self.tmp / "home").rglob("report.json"))
        self.assertEqual(1, len(reports))
        runs = {}

        def collect(node):
            if isinstance(node, dict):
                if node.get("tool") in {cls.id for cls in docker_checkers}:
                    runs[node["tool"]] = node
                for value in node.values():
                    collect(value)
            elif isinstance(node, list):
                for value in node:
                    collect(value)
        collect(json.loads(reports[0].read_text(encoding="utf-8")))
        self.assertEqual({cls.id for cls in docker_checkers}, set(runs))
        for run in runs.values():
            self.assertEqual("skipped", run["status"])
            self.assertIn("only when you start it", run["reason"])
        # The skill page offers Run… from the report's tool list: only where a start by hand would really run.
        tools = {t["id"]: t for t in json.loads(reports[0].read_text(encoding="utf-8"))["tools"]}
        self.assertTrue(all(tools[cls.id]["startable"] for cls in docker_checkers))

    def test_run_is_not_offered_for_a_docker_checker_that_would_be_skipped_anyway(self):
        from skillcheck import adapters
        from skillcheck.adapters import live
        docker_checkers = [live.SkillScanTest, live.SkillEvaluatorT3]
        patches = [mock.patch.object(adapters, "ALL_ADAPTERS", docker_checkers),
                   mock.patch.object(live, "_docker", lambda: True),
                   mock.patch.object(checks, "write_html", lambda data, path: None)]
        patches += [mock.patch.object(cls, "binary", lambda self: "x") for cls in docker_checkers]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.service.settings.update({"llm": False, "live": False})     # live checks off: a start would skip too
        self.service.checks_start({"skill_id": self.skills[0]["id"]})
        self.wait_until(lambda: all(j.status != "running" for j in self.service.jobs._jobs.values()))
        report = next((self.tmp / "home").rglob("report.json"))
        tools = {t["id"]: t for t in json.loads(report.read_text(encoding="utf-8"))["tools"]}
        self.assertFalse(any(tools[cls.id]["startable"] for cls in docker_checkers))

    def test_a_check_cancelled_while_it_waits_ends_cancelled_without_a_check(self):
        with mock.patch.object(checks, "run_check", self.fake_check), \
                mock.patch.object(checks, "write_html", lambda data, path: None):
            jobs = [self.service.checks_start({"skill_id": s["id"]}) for s in self.skills]
            self.wait_until(lambda: self.running == checks.MAX_PARALLEL_CHECKS)
            last = self.service.jobs._jobs[jobs[-1]["id"]]
            self.wait_until(lambda: "Waiting" in last.progress.get("text", ""))
            last.cancel.set()
            self.wait_until(lambda: last.status != "running")
            self.assertEqual(last.status, "cancelled")
            self.release.set()
            self.wait_until(lambda: all(j.status != "running" for j in self.service.jobs._jobs.values()))
        version = self.service.workspace.latest_version(self.skills[-1]["id"])
        self.assertEqual(self.service.checks.for_version(version["id"]), [])
        self.assertEqual(self.service.workspace.skill(self.skills[-1]["id"])["stage"], "imported")


if __name__ == "__main__":
    unittest.main()
