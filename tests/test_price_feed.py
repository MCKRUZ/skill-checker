"""Checking skillcheck's price lists against Anthropic's pricing page, from a saved copy of its table."""
from __future__ import annotations

import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from skillcheck import model_prices, price_feed
from skillcheck.price_feed import PriceCheckError, Rates
from skillcheck.service import api
from skillcheck.service.protocol import ApiError

PAGE = (Path(__file__).parent / "fixtures" / "anthropic-pricing.md").read_text(encoding="utf-8")
TODAY = date(2026, 12, 24)


class ParseTest(unittest.TestCase):
    def test_reads_each_models_five_rates(self) -> None:
        page = price_feed.parse(PAGE, TODAY)
        self.assertEqual(page["claude-fable-5-2"].rates, Rates(8, 10, 16, 0.20, 40))
        self.assertEqual(page["claude-opus-5-5"].rates, Rates(4, 5, 8, 0.20, 20))

    def test_keeps_haikus_long_prompt_price_apart_from_its_normal_one(self) -> None:
        haiku = price_feed.parse(PAGE, TODAY)["claude-haiku-5-5"]
        self.assertEqual(haiku.rates, Rates(0.10, 0.125, 0.20, 0.01, 0.50))
        self.assertEqual(haiku.long, Rates(0.50, 0.625, 1.0, 0.05, 2.50))

    def test_notes_which_models_the_page_calls_retired(self) -> None:
        page = price_feed.parse(PAGE, TODAY)
        self.assertTrue(page["claude-opus-4-1"].retired)
        self.assertFalse(page["claude-opus-5-5"].retired)

    def test_takes_only_the_row_of_a_dated_price_that_applies_today(self) -> None:
        table = ("| Model | Base input tokens | 5m cache writes | 1h cache writes | Cache hits and refreshes | "
                 "Output tokens |\n| :-- | :-- | :-- | :-- | :-- | :-- |\n"
                 "| Claude Sonnet 9 through August 31, 2026 | $1 | $1.25 | $2 | $0.10 | $5 |\n"
                 "| Claude Sonnet 9 starting September 1, 2026 | $2 | $2.50 | $4 | $0.20 | $10 |\n")
        self.assertEqual(price_feed.parse(table, date(2026, 8, 1))["claude-sonnet-9"].rates.input, 1)
        self.assertEqual(price_feed.parse(table, date(2026, 9, 2))["claude-sonnet-9"].rates.input, 2)

    def test_a_page_without_the_table_is_an_error_not_an_empty_list(self) -> None:
        with self.assertRaises(PriceCheckError):
            price_feed.parse("# Pricing\n\nPrices moved to another page.\n", TODAY)

    def test_a_renamed_column_is_a_plain_error_not_a_python_one(self) -> None:
        renamed = PAGE.replace("5m cache writes", "5-minute cache writes")
        self.assertNotEqual(renamed, PAGE, "the fixture's header changed: update this test")
        with self.assertRaisesRegex(PriceCheckError, "layout"):
            price_feed.parse(renamed, TODAY)


class CompareTest(unittest.TestCase):
    def test_todays_page_matches_both_lists(self) -> None:
        self.assertEqual(price_feed.check(TODAY, read=lambda: PAGE)["differ"], [])

    def test_a_changed_rate_is_listed_for_each_list_that_has_it(self) -> None:
        changed = PAGE.replace("| Claude Fable 5.2 | $8 / MTok | $10 / MTok | $16 / MTok | $0.20 / MTok<sup>1</sup> | "
                               "$40 / MTok |",
                               "| Claude Fable 5.2 | $8 / MTok | $10 / MTok | $16 / MTok | $0.20 / MTok<sup>1</sup> | "
                               "$45 / MTok |")
        self.assertNotEqual(changed, PAGE)
        differ = price_feed.check(TODAY, read=lambda: changed)["differ"]
        self.assertEqual({(d["table"], d["model"], d["field"], d["ours"], d["page"]) for d in differ},
                         {("app", "claude-fable-5-2", "output", 40, 45), ("relay", "claude-fable-5-2", "output", 40, 45)})

    def test_every_current_model_on_the_page_has_a_price_so_no_session_counts_as_free(self) -> None:
        current = {m for m, p in price_feed.parse(PAGE, TODAY).items() if not p.retired}
        self.assertEqual(current - set(model_prices.PRICES), set())

    def test_lists_models_the_page_has_and_skillcheck_lacks_but_not_retired_ones(self) -> None:
        row = "| Claude Opus 5.6 |"
        self.assertEqual(PAGE.count(row), 1)
        page = PAGE.replace(row, "| Claude Opus 99 | $1 / MTok | $1.25 / MTok | $2 / MTok | $0.10 / MTok | $5 / MTok |\n"
                            "| Claude Opus 98 (retired) | $1 / MTok | $1.25 / MTok | $2 / MTok | $0.10 / MTok | "
                            "$5 / MTok |\n" + row)
        self.assertEqual(price_feed.check(TODAY, read=lambda: page)["new_on_page"], ["claude-opus-99"])

    def test_lists_models_skillcheck_prices_that_the_page_no_longer_has(self) -> None:
        trimmed = "\n".join(l for l in PAGE.splitlines() if "Claude Haiku 4.5" not in l)
        self.assertIn("claude-haiku-4-5", price_feed.check(TODAY, read=lambda: trimmed)["gone_from_page"])

    def test_a_page_that_cant_be_read_is_an_error(self) -> None:
        def broken() -> str:
            raise PriceCheckError("Couldn't read Anthropic's pricing page: offline")
        with self.assertRaises(PriceCheckError):
            price_feed.check(TODAY, read=broken)



class HandlerTest(unittest.TestCase):
    def test_the_app_gets_a_plain_error_when_the_page_cant_be_read(self) -> None:
        with mock.patch.object(price_feed, "fetch", side_effect=PriceCheckError("Couldn't read it: offline")):
            with self.assertRaises(ApiError) as e:
                api._check_prices()
        self.assertIn("offline", str(e.exception))


if __name__ == "__main__":
    unittest.main()
