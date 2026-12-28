"""What Claude's API would charge for the tokens a session used: Anthropic's list prices, per million tokens.

Taken from https://platform.claude.com/docs/en/about-claude/pricing on PRICES_AS_OF. A cache write costs 1.25 times the
input price for five minutes and twice the input price for an hour; a cache read has its own price per model. A model
not listed here has no price, never a guessed one."""
from __future__ import annotations

import re
from dataclasses import dataclass

PRICES_AS_OF = "2026-12-28"
PRICES_URL = "https://platform.claude.com/docs/en/about-claude/pricing"
WRITE_5M = 1.25
WRITE_1H = 2.0
US_ONLY = 1.1               # inference_geo "us", on Claude 4.6 and later
HAIKU_LONG_PROMPT = 100_000  # Claude Haiku 5.5 charges more for a prompt over this many tokens
_DATED = re.compile(r"-\d{8}$")


@dataclass(frozen=True)
class Price:
    input: float
    output: float
    cache_read: float
    fast: float | None = None          # multiplier for speed "fast", where the model offers it
    us_only: bool = True               # whether a US-only request costs 1.1 times as much
    long: "Price | None" = None        # prices for a prompt over HAIKU_LONG_PROMPT tokens


_OPUS_45 = Price(5, 25, 0.50)
_OPUS_41 = Price(15, 75, 1.50, us_only=False)
_SONNET_46 = Price(3, 15, 0.30)
_SONNET_45 = Price(3, 15, 0.30, us_only=False)

PRICES: dict[str, Price] = {
    "claude-fable-5-2": Price(8, 40, 0.20, fast=2),
    "claude-mythos-5-2": Price(8, 40, 0.20, fast=2),
    "claude-fable-5-1": Price(10, 50, 0.25),
    "claude-mythos-5-1": Price(10, 50, 0.25),
    "claude-fable-5": Price(10, 50, 1.00),
    "claude-mythos-5": Price(10, 50, 1.00),
    "claude-opus-5-6": Price(4, 20, 0.20, fast=2),
    "claude-opus-5-5": Price(4, 20, 0.20, fast=2),
    "claude-opus-5": Price(5, 25, 0.50, fast=2),
    "claude-opus-4-8": _OPUS_45,
    "claude-opus-4-7": _OPUS_45,
    "claude-opus-4-6": _OPUS_45,
    "claude-opus-4-5": Price(5, 25, 0.50, us_only=False),
    "claude-opus-4-1": _OPUS_41,
    "claude-opus-4": _OPUS_41,
    "claude-sonnet-5-6": Price(2, 10, 0.10),
    "claude-sonnet-5-5": Price(2, 10, 0.10),
    "claude-sonnet-5": Price(2, 10, 0.20),
    "claude-sonnet-4-6": _SONNET_46,
    "claude-sonnet-4-5": _SONNET_45,
    "claude-sonnet-4": _SONNET_45,
    "claude-haiku-5-5": Price(0.10, 0.50, 0.01, long=Price(0.50, 2.50, 0.05)),
    "claude-haiku-4-5": Price(1, 5, 0.10, us_only=False),
}


def price_of(model: str) -> Price | None:
    """The price list entry for a model id as logged; a dated id (claude-haiku-4-5-20251001) prices as its model."""
    return PRICES.get(model) or PRICES.get(_DATED.sub("", model))


@dataclass(frozen=True)
class Tokens:
    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_5m: int = 0
    cache_1h: int = 0

    @property
    def prompt(self) -> int:
        return self.input + self.cache_read + self.cache_5m + self.cache_1h

    @property
    def total(self) -> int:
        return self.prompt + self.output


def cost(model: str, tokens: Tokens, speed: str = "standard", geo: str = "", long: bool = False) -> float | None:
    """Dollars at API prices, or None when the model, or the speed it ran at, has no listed price."""
    price = price_of(model)
    if price is None:
        return None
    if long and price.long:
        price = price.long
    factor = 1.0
    if speed == "fast":
        if price.fast is None:
            return None
        factor *= price.fast
    if geo == "us" and price.us_only:
        factor *= US_ONLY
    dollars = (tokens.input * price.input + tokens.output * price.output + tokens.cache_read * price.cache_read
               + tokens.cache_5m * price.input * WRITE_5M + tokens.cache_1h * price.input * WRITE_1H)
    return dollars * factor / 1_000_000
