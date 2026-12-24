"""Choosing the model each Claude action uses: in Settings, and for one click."""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from skillcheck import claude_models as cm
from skillcheck import model_prices
from skillcheck.sandbox import relay
from skillcheck.service.protocol import ApiError

# The actions whose spending the sealed box's relay counts: writing test tasks (skill_tasks prices each call with the
# relay's table) and every run in the box (waza, plugin eval, SkillOpt). Add an action here if it starts using the relay.
RELAY_PRICED = ("write_tasks", "test_skill")
from skillcheck.service.settings import Settings
from skillcheck.service.store import Store


class ClaudeModelsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.settings = Settings(Store(self.tmp / "app.db"))

    def tearDown(self) -> None:
        self.settings.store.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_each_action_starts_at_the_model_it_used_before(self) -> None:
        before = {"explain_hook": cm.OPUS, "fix_hook": cm.OPUS, "grade": cm.OPUS, "make": "",
                  "write_tasks": cm.OPUS, "test_skill": cm.SONNET, "mcp_summary": cm.HAIKU,
                  "explain_hooks_auto": cm.OPUS, "second_look": cm.OPUS, "improve_auto": "", "checks": cm.HAIKU}
        for key, model in before.items():
            self.assertEqual(cm.model_for(self.settings, key), model, key)

    def test_a_setting_is_what_the_action_then_uses(self) -> None:
        self.settings.update({"model_explain_hook": cm.SONNET})
        self.assertEqual(cm.model_for(self.settings, "explain_hook"), cm.SONNET)

    def test_a_click_can_choose_a_model_for_that_click_only(self) -> None:
        self.assertEqual(cm.model_for(self.settings, "explain_hook", cm.FABLE), cm.FABLE)
        self.assertEqual(cm.model_for(self.settings, "explain_hook"), cm.OPUS)

    def test_an_action_that_runs_on_its_own_takes_no_per_click_model(self) -> None:
        with self.assertRaises(cm.ModelError):
            cm.model_for(self.settings, "second_look", cm.HAIKU)

    def test_an_unknown_or_unallowed_model_is_refused_with_a_reason(self) -> None:
        for key, value in [("model_grade", "gpt-5"), ("model_grade", ""), ("model_grade", 3),
                           ("model_test_skill", cm.HAIKU)]:
            with self.assertRaises(ApiError, msg=f"{key}={value!r}"):
                self.settings.update({key: value})
        with self.assertRaises(ApiError) as e:
            self.settings.update({"model_test_skill": cm.HAIKU})
        self.assertIn("judge", str(e.exception))
        with self.assertRaises(cm.ModelError):
            cm.model_for(self.settings, "grade", "claude-opus-4-1")

    def test_claude_codes_own_default_only_where_offered(self) -> None:
        self.settings.update({"model_make": cm.OPUS})
        self.assertEqual(cm.model_for(self.settings, "make", ""), "", "a click may pick Claude Code's default")
        with self.assertRaises(cm.ModelError):
            cm.model_for(self.settings, "grade", "")
        self.assertEqual(self.settings.update({"model_make": ""})["model_make"], "")
        self.assertEqual(self.settings.update({"model_make": cm.OPUS})["model_make"], cm.OPUS)

    def test_every_offered_model_has_a_price_and_the_estimate_uses_it(self) -> None:
        for m in cm.view()["models"]:
            self.assertIsNotNone(m["input_usd"], m["id"])
        # Opus 5.5: $4 in, $20 out per million tokens; 4,000 characters is about 1,000 tokens.
        estimate = cm.estimate_usd(cm.OPUS, 4000, 1000)
        assert estimate is not None
        self.assertAlmostEqual(estimate, (1000 * 4 + 1000 * 20) / 1e6)
        self.assertIsNone(cm.estimate_usd("", 4000, 1000))

    def test_the_view_lists_every_action_with_only_the_models_it_allows(self) -> None:
        view = {f["key"]: f for f in cm.view()["features"]}
        self.assertEqual(set(view), {f.key for f in cm.FEATURES})
        self.assertNotIn(cm.HAIKU, view["test_skill"]["allowed"])
        self.assertEqual(view["make"]["allowed"][0], "")
        self.assertNotIn("", view["grade"]["allowed"])


if __name__ == "__main__":
    unittest.main()


class RelayPricesTest(unittest.TestCase):
    def test_every_model_offered_for_a_relay_priced_action_has_a_relay_price(self) -> None:
        for key in RELAY_PRICED:
            feature = cm.BY_KEY[key]
            for model in cm.CHOICES:
                if feature.allows(model):
                    self.assertIn(model, relay.PRICES, f"{key} offers {model}, which the relay can't price")

    def test_the_relay_and_the_app_charge_the_same_for_every_model_both_know(self) -> None:
        for model, (fresh, output, read, write_5m, write_1h) in relay.PRICES.items():
            price = model_prices.price_of(model)
            self.assertIsNotNone(price, model)
            self.assertEqual((fresh, output, read), (price.input, price.output, price.cache_read), model)
            self.assertAlmostEqual(write_5m, price.input * model_prices.WRITE_5M, msg=model)
            self.assertAlmostEqual(write_1h, price.input * model_prices.WRITE_1H, msg=model)
        for model, (size, (fresh, output, read, write_5m, write_1h)) in relay.LONG_PROMPT.items():
            long = model_prices.price_of(model).long
            self.assertIsNotNone(long, model)
            self.assertEqual((fresh, output, read), (long.input, long.output, long.cache_read), model)
            self.assertEqual(size, model_prices.HAIKU_LONG_PROMPT, model)
