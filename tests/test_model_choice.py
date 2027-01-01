"""Each Claude action runs with the model chosen for it: a click's own choice, else its setting; and an answer kept
from one model is not reused for another."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skillcheck import claude_models as cm  # noqa: E402
from skillcheck.adapters import Context, live  # noqa: E402
from skillcheck.service import hook_detail, looks  # noqa: E402
from skillcheck.service import second_look as sl  # noqa: E402
from skillcheck.service.protocol import ApiError  # noqa: E402
from skillcheck.service.settings import DEFAULTS, Settings  # noqa: E402


class FakeSettings(Settings):
    """Settings over a plain dict, with the defaults behind it."""

    def __init__(self, values: dict) -> None:
        self.values = values

    def get(self, key: str):
        return self.values.get(key, DEFAULTS[key])

    def all(self) -> dict:
        return {k: self.get(k) for k in DEFAULTS}


class ModelForActionTest(unittest.TestCase):
    def test_a_click_uses_its_own_choice_else_the_setting_and_refuses_a_model_not_offered(self):
        s = FakeSettings({"model_explain_hook": cm.SONNET})
        self.assertEqual(s.model("explain_hook"), cm.SONNET)
        self.assertEqual(s.model("explain_hook", cm.FABLE), cm.FABLE)
        with self.assertRaises(ApiError):
            s.model("explain_hook", "gpt-5")
        with self.assertRaises(ApiError):
            s.model("test_skill", cm.HAIKU)          # the plugin eval's judge is Haiku

    def test_make_may_choose_claude_codes_own_default_for_one_click(self):
        self.assertEqual(FakeSettings({"model_make": cm.OPUS}).model("make", ""), "")

    def test_an_automatic_action_uses_its_own_setting_and_takes_no_click_choice(self):
        s = FakeSettings({"model_second_look": cm.SONNET, "model_explain_hook": cm.FABLE,
                          "model_explain_hooks_auto": cm.HAIKU, "model_checks": cm.SONNET})
        self.assertEqual(s.model("explain_hooks_auto"), cm.HAIKU)
        self.assertEqual(looks.Looks(None, s, lambda skill: True)._model(), cm.SONNET)
        self.assertEqual(s.check_options({})["llm_model"], cm.SONNET)
        with self.assertRaises(ApiError):
            s.model("second_look", cm.OPUS)

    def test_the_screens_get_each_actions_current_model(self):
        features = {f["key"]: f for f in FakeSettings({"model_grade": cm.FABLE}).models()["features"]}
        self.assertEqual(features["grade"]["current"], cm.FABLE)
        self.assertEqual(features["make"]["current"], "")


class KeptAnswersTest(unittest.TestCase):
    def test_an_answer_is_kept_per_model(self):
        self.assertNotEqual(looks.asked_with(cm.OPUS), looks.asked_with(cm.SONNET))
        self.assertNotEqual(hook_detail._key("hook", cm.OPUS), hook_detail._key("hook", cm.SONNET))
        self.assertNotEqual(hook_detail._key("hook", cm.OPUS), hook_detail._text_key("hook"))


class CommandLineTest(unittest.TestCase):
    def test_the_second_look_asks_the_chosen_model(self):
        reply = SimpleNamespace(rc=0, stdout=json.dumps({"result": "fine", "total_cost_usd": 0.1}), stderr="")
        with mock.patch.object(sl, "which", return_value="claude"), \
                mock.patch.object(sl, "stream", return_value=reply) as stream:
            sl.ask_claude("question", model=cm.SONNET)
        cmd = stream.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--model") + 1], cm.SONNET)

    def test_the_llm_checks_ask_the_model_in_their_context(self):
        reply = SimpleNamespace(rc=0, stdout="answer", stderr="")
        with mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": ""}), \
                mock.patch.object(live, "which", return_value="claude"), \
                mock.patch.object(live, "stream", return_value=reply) as stream:
            live.LLM(cm.FABLE).ask("question")
        cmd = stream.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--model") + 1], cm.FABLE)
        with mock.patch.object(live, "LLM") as llm:
            live.TriggerTest().run_library([], Context(out_dir=Path("."), llm_model=cm.SONNET))
        llm.assert_called_once_with(cm.SONNET)


if __name__ == "__main__":
    unittest.main()


class ClickReachesTheWorkTest(unittest.TestCase):
    """The class: a button's request names a model. Every click action, entered through the engine's own requests,
    must run with that model and not its setting; a required argument proves only that some model arrives."""

    def setUp(self) -> None:
        import io
        import shutil
        import tempfile
        from skillcheck.service.api import Service
        from skillcheck.service.protocol import Channel
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        claude = self.tmp / "home" / ".claude"
        claude.mkdir(parents=True)
        (claude / "CLAUDE.md").write_text("# Mine\n\nKeep it short.\n", encoding="utf-8")
        self.service = Service(Channel(io.StringIO()), home=self.tmp / "app", makers=[], claude_home=self.tmp / "home")
        self.addCleanup(self.service.store.close)
        self.addCleanup(self.service.jobs.wait_all)
        self.got: list[tuple[str, str]] = []

    def record(self, name: str, model_at: int):
        def recorder(*args, **kwargs):
            self.got.append((name, (list(args) + list(kwargs.values()))[model_at]))
            return {"id": "job_x", "status": "running"}
        return recorder

    def test_each_click_runs_with_the_model_it_names(self):
        s = self.service
        picked = cm.FABLE
        for key in ("explain_hook", "fix_hook", "grade", "write_tasks", "test_skill", "make"):
            self.assertNotEqual(s.settings.get(cm.feature(key).setting), picked, f"{key} must start elsewhere")
        s.hook_detail.explain = self.record("explain_hook", 1)
        s.hook_claude_fix.start = self.record("fix_hook", 1)
        s.grading.start = self.record("grade", 0)
        s.trials.write = self.record("write_tasks", 1)
        s.trials.score = self.record("test_skill", 2)
        s.trials.improve = self.record("test_skill/skillopt", 1)
        s._free = lambda *a: None
        s.workspace.latest_version = lambda skill_id: {"id": "v1"}
        s.workspace.version = lambda version_id: {"skill_id": "s1", "settled": None}
        s.improver.maker = lambda maker_id=None: "maker"
        s._improve = self.record("make/improve", 2)
        s.improver.create = self.record("make/create", 4)
        handlers = s.handlers()
        for method, params in (("hooks.explain", {"id": "h1"}), ("hooks.fix_claude_ask", {"id": "h1"}),
                               ("grading.run", {}), ("trials.write_tasks", {"skill_id": "s1"}),
                               ("trials.score", {"version_id": "v1"}), ("trials.improve", {"version_id": "v1"}),
                               ("improve.start", {"skill_id": "s1"}),
                               ("make.create", {"name": "csv-table", "description": "Turns CSV into tables."})):
            handlers[method]({**params, "model": picked})
        s.jobs.wait_all()
        self.assertEqual(sorted(self.got), sorted([
            ("explain_hook", picked), ("fix_hook", picked), ("grade", picked), ("write_tasks", picked),
            ("test_skill", picked), ("test_skill/skillopt", picked), ("make/improve", picked),
            ("make/create", picked)]))

    def test_the_server_test_and_the_review_run_with_the_model_they_name(self):
        from skillcheck.service.review_runs import Run
        s = self.service
        asked: list[tuple[str, object]] = []
        real = s.settings.model
        s.settings.model = lambda feature, chosen=None: asked.append((feature, chosen)) or real(feature, chosen)
        with self.assertRaises(ApiError):                 # no such server; the model is settled before that
            s.handlers()["servers.test"]({"key": "nope", "model": cm.SONNET})
        self.assertIn(("mcp_summary", cm.SONNET), asked)

        ran: list[str] = []
        s.review.run = lambda prompt, folder, tools, model, budget, cancel: ran.append(model) or Run("{}", 0.0, False)
        s.handlers()["review.start"]({"scope": "user", "model": cm.SONNET, "check_model": cm.HAIKU})
        s.jobs.wait_all()
        self.assertTrue(ran and ran[0] == cm.SONNET, ran)


class AnswersKeptBeforeModelsTest(unittest.TestCase):
    """Answers paid for before models could be chosen are still found with the default model, so nothing is bought
    again just because the app was updated."""

    def test_a_second_look_kept_before_is_found_with_the_default_model(self):
        before = __import__("hashlib").sha256(f"claude-opus-5-5\0{sl.RULES}".encode()).hexdigest()[:12]
        self.assertEqual(looks.asked_with(cm.feature("second_look").default), before)

    def test_a_hook_explanation_kept_before_is_found_with_the_default_model(self):
        import shutil
        import tempfile
        from skillcheck.service.store import Store
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        store = Store(tmp / "app.db")
        self.addCleanup(store.close)
        payload = "PreToolUse: Bash\nguard.py"
        old_key = __import__("hashlib").sha256(f"{hook_detail.ASKED_AS}\n{payload}".encode()).hexdigest()
        with store.transaction() as db:                   # as a row written before models could be chosen
            db.execute("INSERT INTO hook_explanations (key, text, cost_usd, at, model, verdict) "
                       "VALUES (?, ?, ?, ?, ?, ?)",
                       (old_key, "It blocks force pushes.", 0.05, "2026-12-20T10:00:00+00:00", cm.OPUS, "fine"))
        detail = SimpleNamespace(store=store)
        for f in ("explain_hook", "explain_hooks_auto"):
            kept = hook_detail.HookDetail._kept(detail, payload, cm.feature(f).default)
            self.assertEqual((kept or {}).get("text"), "It blocks force pushes.", f)
        self.assertIsNone(hook_detail.HookDetail._kept(detail, payload, cm.SONNET), "another model asks again")
