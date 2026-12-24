"""What Review with Claude covers beyond CLAUDE.md and rules (files a hook sends, agent files), and that what the
evidence pack copies from notes and the usage report reaches Claude with keys hidden."""
from __future__ import annotations

import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from skillcheck.service import review_pack
from skillcheck.service.file_changes import FileChanges
from skillcheck.service.instruction_review import USER, InstructionReview
from skillcheck.service.jobs import Jobs
from skillcheck.service.memory import Memory
from skillcheck.service.projects import log_folder
from skillcheck.service.protocol import ApiError, Channel
from skillcheck.service.review_pieces import free_checks
from skillcheck.service.review_runs import Run, RunError
from skillcheck.service.settings import Settings
from skillcheck.service.store import Store
from test_instruction_review import CLAUDE_MD, FakeInsights

RESPOND = "# How to respond\n\nShort replies.\n\n## Wording\n\nPlain words.\n"
AGENT = "---\nname: planner\ndescription: Plans big features.\ntools: Read, Grep\n---\n\n# Planner\n\nPlan first.\n"
KEYS = {
    "known": "sk-ant-" + "api03-PLANTEDKEY1234567890abcdef",
    "quoted": 'api_key = "Plain4Quoted9Secret"',
    "pem": "-----BEGIN RSA " + "PRIVATE KEY-----\nMIIEPLANTEDPEMBODY\n-----END RSA " + "PRIVATE KEY-----",
    "bare_random": "Zq8XvT3mLp0Rk7Wn2Yb5Hc9Jd4Fg6Sa1",          # a pasted key with no name or known shape
    "named": "password: hunter2go",
    # Shapes the first masker missed (security review, Dec 23). Built from pieces so no scanner takes them for keys.
    "env_key": "AZURE_OPENAI_KEY=" + "0f9e8d7c6b5a4" + "f3e2d1c0b9a8f7e6d",
    "conn": "Endpoint=x;AccountKey=" + "Qm9ndXNLZXk/" + "Rm9yVGVzdHM+Pz0=;",
    "stripe": "sk_" + "live_" + "51PLANTEDstripe0000",
    "hf": "hf_" + "PLANTEDhuggingface0000000000000000",
    "webhook": "https://discord.com/api/" + "webhooks/123/PLANTEDhook",
    "bearer": "curl -H 'Authorization: bearer " + "abc123PLANTEDbearer'",
}
HIDDEN = ("PLANTEDKEY1234567890", "Plain4Quoted9Secret", "MIIEPLANTEDPEMBODY", KEYS["bare_random"], "hunter2go",
          "f3e2d1c0b9a8f7e6d", "Rm9yVGVzdHM", "PLANTEDstripe", "PLANTEDhuggingface", "PLANTEDhook", "PLANTEDbearer")
SAFE = ("DevSecret:HEYGEN_API_KEY", "the password manager fills it in", "Token validation must be strict",
        "C--Users-kruz7-OneDrive-Documents-Code-Repos-MCKRUZ-skill-checker", "3f2b1c4e-9a8d-4e7f-b6c5-1d2e3f4a5b6c",
        "run /tokeneconomizer:toolprune restore")


class CoverageTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.home = self.tmp / "home"
        claude = self.home / ".claude"
        (claude / "hooks").mkdir(parents=True)
        (claude / "agents" / "mine").mkdir(parents=True)
        (claude / "CLAUDE.md").write_text(CLAUDE_MD, encoding="utf-8")
        respond = claude / "how-to-respond.md"
        respond.write_text(RESPOND, encoding="utf-8")
        exec_note = claude / "exec-note.md"
        exec_note.write_text("# Exec\n\nSent by an exec-form hook.\n", encoding="utf-8")
        (claude / "hooks" / "inject.mjs").write_text(
            f'const SOURCE = "{respond.as_posix()}";\n// also CLAUDE.md, and "{(claude / "gone.md").as_posix()}"\n',
            encoding="utf-8")
        (claude / "hooks" / "exec.mjs").write_text(f'read("{exec_note.as_posix()}")\n', encoding="utf-8")
        (claude / "agents" / "mine" / "planner.md").write_text(AGENT, encoding="utf-8")
        (claude / "agents" / "lean.md").write_text(AGENT.replace("planner", "lean"), encoding="utf-8")
        (claude / "settings.json").write_text(json.dumps({"hooks": {"UserPromptSubmit": [{"hooks": [
            {"type": "command", "command": f'node "{(claude / "hooks" / "inject.mjs").as_posix()}"'},
            {"type": "command", "command": "node", "args": [str(claude / "hooks" / "exec.mjs")]}]}]}}),
            encoding="utf-8")
        self.store = Store(self.tmp / "app" / "app.db")
        self.jobs = Jobs(Channel(io.StringIO()))
        self.memory = Memory(self.home, FileChanges(self.store, self.tmp / "app"), self.tmp / "no-managed.md")
        self.replies: dict[str, Run] = {}
        self.review = InstructionReview(self.store, Settings(self.store), self.jobs, self.memory, FakeInsights(),
                                        self.tmp / "app", run=self._run)

    def tearDown(self) -> None:
        self.jobs.wait_all()
        self.store.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, prompt, folder, tools, model, budget, cancel) -> Run:
        step = "research" if "WebSearch" in tools else "check" if "checking another model" in prompt else "review"
        if step not in self.replies:
            raise RunError(f"no {step} reply", 0.1)
        return self.replies[step]

    def _pieces(self) -> list[dict]:
        return free_checks(self.review._files(USER))["pieces"]

    def _piece(self, file: str, heading: str) -> dict:
        return next(p for p in self._pieces() if p["file"] == file and p["heading"] == heading)

    def _reviewed(self, rows: list[dict]) -> dict:
        self.replies.update({"research": Run("Notes [https://code.claude.com/docs/en/memory]", 0.1, False),
                             "review": Run(json.dumps({"summary": "ok", "pieces": rows}), 0.2, False),
                             "check": Run(json.dumps({"checks": []}), 0.1, False)})
        job = self.review.start(USER)
        self.jobs.wait_all(30)
        self.assertEqual(self.jobs.get(job["id"]).status, "done", self.jobs.get(job["id"]).error)
        return self.review.latest(USER)

    def _change(self, piece: dict, proposed: str) -> dict:
        return {"piece": piece["id"], "rec": "change", "title": "t", "advice": "a", "confidence": "High",
                "proposed": proposed, "evidence": [{"source": "files/CLAUDE.md", "quote": "Intro line."}]}

    def test_a_file_a_hook_sends_and_every_agent_file_are_reviewed_with_how_they_load(self) -> None:
        files = {f.name: f for f in self.review._files(USER) if f.under_review}
        self.assertEqual(sorted(files), ["CLAUDE.md", "agents/lean.md", "agents/mine/planner.md", "exec-note.md",
                                         "how-to-respond.md"])
        self.assertIn("every message", files["how-to-respond.md"].loads)
        self.assertIn("agent", files["agents/mine/planner.md"].loads)
        free = free_checks(list(files.values()))
        self.assertGreater(free["every_message_tokens"], 0)
        self.assertEqual(free["every_message_tokens"], sum(f["tokens"] for f in free["files"]
                                                           if f["name"] in ("how-to-respond.md", "exec-note.md")))

    def test_a_hook_naming_a_file_outside_the_claude_folder_or_in_session_folders_adds_nothing(self) -> None:
        claude = self.home / ".claude"
        elsewhere, session_note = self.home / "elsewhere.md", claude / "projects" / "C--p" / "memory" / "n.md"
        session_note.parent.mkdir(parents=True)
        for f in (elsewhere, session_note):
            f.write_text("# Private\n\nnot for the review\n", encoding="utf-8")
        (claude / "hooks" / "inject.mjs").write_text(
            f'read("{(claude / "how-to-respond.md").as_posix()}"); log("{elsewhere.as_posix()}"); '
            f'log("{session_note.as_posix()}")\n', encoding="utf-8")
        names = {f.name for f in self.review._files(USER)}
        self.assertIn("how-to-respond.md", names)
        self.assertFalse({n for n in names if "elsewhere" in n or n.startswith("projects/")}, names)

    def test_a_project_reviews_only_its_own_hook_files_and_sees_yours_as_context(self) -> None:
        project = self.tmp / "proj"
        (project / ".claude" / "agents").mkdir(parents=True)
        (project / "CLAUDE.md").write_text("# Project\n\nBuild with npm.\n", encoding="utf-8")
        (project / ".claude" / "brief.md").write_text("# Brief\n\nProject words.\n", encoding="utf-8")
        (project / ".claude" / "agents" / "helper.md").write_text(AGENT, encoding="utf-8")
        mine = self.home / ".claude" / "how-to-respond.md"
        (project / ".claude" / "settings.json").write_text(json.dumps({"hooks": {"SessionStart": [{"hooks": [
            {"type": "command", "command": f'cat "{(project / ".claude" / "brief.md").as_posix()}" '
                                           f'"{mine.as_posix()}" "{(self.home / "elsewhere.md").as_posix()}"'}]}]}}),
            encoding="utf-8")
        (self.home / "elsewhere.md").write_text("# Private\n", encoding="utf-8")
        (self.home / ".claude.json").write_text(json.dumps({"projects": {str(project): {}}}), encoding="utf-8")
        scope = next(s["id"] for s in self.review.scopes()["scopes"] if s["id"] != USER)
        files = {f.name: f.under_review for f in self.review._files(scope)}
        self.assertTrue(files[".claude/brief.md"])
        self.assertTrue(files[".claude/agents/helper.md"])
        self.assertFalse(files["yours/how-to-respond.md"])
        self.assertFalse([n for n in files if "elsewhere" in n], files)

    def test_changes_to_a_hook_file_and_an_agent_apply_and_undo_byte_for_byte(self) -> None:
        respond = self.home / ".claude" / "how-to-respond.md"
        agent = self.home / ".claude" / "agents" / "mine" / "planner.md"
        before = respond.read_bytes(), agent.read_bytes()
        wording, planner = self._piece("how-to-respond.md", "## Wording"), self._piece("agents/mine/planner.md", "# Planner")
        view = self._reviewed([self._change(wording, "## Wording\n\nShort words."),
                               self._change(planner, "# Planner\n\nAsk first.")])
        for item in view["result"]["items"]:
            self.review.decide(view["review"]["id"], item["id"], "proposal", "")
        self.review.apply(view["review"]["id"])
        self.assertIn("Short words.", respond.read_text(encoding="utf-8"))
        self.assertIn("Ask first.", agent.read_text(encoding="utf-8"))
        self.assertIn("name: planner", agent.read_text(encoding="utf-8"))
        self.review.undo(view["review"]["id"])
        self.assertEqual((respond.read_bytes(), agent.read_bytes()), before)

    def test_an_agent_left_without_its_name_or_description_is_not_changed(self) -> None:
        agent = self.home / ".claude" / "agents" / "lean.md"
        before = agent.read_bytes()
        top = next(p for p in self._pieces() if p["file"] == "agents/lean.md" and p["start"] == 1)
        view = self._reviewed([self._change(top, "---\ntools: Read\n---\n")])
        self.review.decide(view["review"]["id"], view["result"]["items"][0]["id"], "proposal", "")
        with self.assertRaises(ApiError):
            self.review.apply(view["review"]["id"])
        self.assertEqual(agent.read_bytes(), before)

    def test_notes_and_the_usage_report_reach_the_pack_with_keys_hidden(self) -> None:
        project = self.tmp / "proj"
        project.mkdir()
        (self.home / ".claude.json").write_text(json.dumps({"projects": {str(project): {}}}), encoding="utf-8")
        notes = log_folder(self.home, project) / "memory"
        notes.mkdir(parents=True)
        (notes / "MEMORY.md").write_text("- [keys](keys.md) — where keys live\n", encoding="utf-8")
        (notes / "keys.md").write_text("\n".join(f"{k}: {v}" for k, v in KEYS.items()) + "\n" + "\n".join(SAFE),
                                       encoding="utf-8")

        class KeyInsights(FakeInsights):
            def report(self, file: str) -> dict:
                return {"html": f"<p>pasted {KEYS['known']} here</p>"}
        self.review.insights = KeyInsights()
        view = self._reviewed([])
        pack = self.tmp / "app" / "reviews" / view["review"]["id"] / "pack"
        everything = "".join(f.read_text(encoding="utf-8") for f in pack.rglob("*") if f.is_file())
        self.assertIn("where keys live", everything)
        for secret in HIDDEN:
            self.assertNotIn(secret, everything)
        for words in SAFE:
            self.assertIn(words, everything)


class MaskProseTest(unittest.TestCase):
    def test_a_key_at_the_end_of_a_long_text_is_masked_before_the_text_is_cut(self) -> None:
        folder, home = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        self.addCleanup(shutil.rmtree, home, True)
        review_pack.build(folder, home, [], {"files": [], "repeats": [], "every_session_tokens": 0,
                                             "every_message_tokens": 0}, [], "", None,
                          {"note": "x" * (review_pack.MAX_OUTCOMES_CHARS - 30) + KEYS["known"]})
        self.assertNotIn("sk-ant", (folder / "usage-outcomes.json").read_text(encoding="utf-8"))

    def test_keys_in_prose_are_hidden_and_ordinary_words_are_not(self) -> None:
        text = "\n".join(KEYS.values()) + "\n" + "\n".join(SAFE)
        out = review_pack.masked_prose(text)
        for value in HIDDEN:
            self.assertNotIn(value, out)
        for words in SAFE:
            self.assertIn(words, out)


if __name__ == "__main__":
    unittest.main()
