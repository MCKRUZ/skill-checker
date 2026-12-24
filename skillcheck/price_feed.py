"""Compares skillcheck's two price lists with Anthropic's own pricing page, and says what differs. Never changes a price.

skillcheck keeps prices by hand in two places: model_prices.py (what the app shows and adds up) and sandbox/relay.py
(what the sealed box's relay charges against the spending limit). Both drift when Anthropic changes a price or adds a
model, and nothing notices. This reads the page's Markdown twin and lists every rate that differs, every model the page
has that skillcheck doesn't, and every model skillcheck has that the page no longer lists.

The table parsing is adapted from acumen's pricefeed.py (https://github.com/scverse/acumen, MIT License,
Copyright (c) 2026, Pau Badia i Mompel). Unlike acumen it keeps Haiku's two prompt-size rows apart instead of letting
the second overwrite the first, and it notes which rows the page marks retired."""
from __future__ import annotations

import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime
from typing import Callable

from . import model_prices
from .sandbox import relay

PRICES_PAGE = "https://platform.claude.com/docs/en/about-claude/pricing.md"
FIELDS = ("input", "write_5m", "write_1h", "cache_read", "output")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_THROUGH = re.compile(r"\bthrough\s+([A-Z][a-z]+ \d{1,2}, \d{4})")
_STARTING = re.compile(r"\bstarting\s+([A-Z][a-z]+ \d{1,2}, \d{4})")
_OVER = re.compile(r"\bover\s+[\d,]+\s+tokens")


class PriceCheckError(RuntimeError):
    """The page couldn't be read, or held no table this code understands."""


@dataclass(frozen=True)
class Rates:
    """Dollars per million tokens, as the page lists them."""
    input: float
    write_5m: float
    write_1h: float
    cache_read: float
    output: float


@dataclass(frozen=True)
class PageModel:
    rates: Rates
    long: Rates | None = None          # the price above a prompt size, where the page lists one
    retired: bool = False


def fetch(timeout: float = 30.0) -> str:
    """The pricing page's Markdown. Only ever this one fixed https address."""
    request = urllib.request.Request(PRICES_PAGE, headers={"User-Agent": "skillcheck-price-check"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise PriceCheckError(f"Couldn't read Anthropic's pricing page: {e}") from e


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _model_table(markdown: str) -> tuple[list[str], list[list[str]]]:
    """The first table whose header names base input and cache hits: the per-model price table."""
    lines = markdown.splitlines()
    for index, line in enumerate(lines[:-1]):
        header = [c.lower() for c in _cells(line)] if line.lstrip().startswith("|") else []
        if not (any("base input" in c for c in header) and any("cache hits" in c for c in header)):
            continue
        if not re.fullmatch(r"\|[\s:|-]+\|", lines[index + 1].strip()):
            continue
        rows = []
        for row in lines[index + 2:]:
            if not row.lstrip().startswith("|"):
                break
            rows.append(_cells(row))
        return header, rows
    raise PriceCheckError("Anthropic's pricing page has no model price table any more, so its layout has changed")


def _money(cell: str) -> float | None:
    match = re.search(r"\$\s*([0-9]+(?:\.[0-9]+)?)", cell)
    return float(match.group(1)) if match else None


def _in_effect(label: str, today: date) -> bool:
    """Whether a row dated "through …" or "starting …" applies today."""
    for pattern, active in ((_THROUGH, lambda d: today <= d), (_STARTING, lambda d: today >= d)):
        match = pattern.search(label)
        if match and not active(datetime.strptime(match.group(1), "%B %d, %Y").date()):
            return False
    return True


def _model_id(label: str) -> str:
    """The name before any note in brackets, which can hold brackets of its own ("(retired, except … (Google
    managed) and Bedrock)"), and before any "through …" or "starting …" date."""
    name = label.split("(", 1)[0]
    name = _THROUGH.split(_STARTING.split(name, 1)[0], 1)[0]
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", name.lower())).strip("-")


def parse(markdown: str, today: date) -> dict[str, PageModel]:
    """Every Claude model the page prices today, by API model id."""
    header, rows = _model_table(markdown)
    column = {"input": next(i for i, c in enumerate(header) if "base input" in c),
              "write_5m": next(i for i, c in enumerate(header) if "5m cache" in c),
              "write_1h": next(i for i, c in enumerate(header) if "1h cache" in c),
              "cache_read": next(i for i, c in enumerate(header) if "cache hits" in c),
              "output": next(i for i, c in enumerate(header) if "output" in c)}
    found: dict[str, PageModel] = {}
    for row in rows:
        if len(row) <= max(column.values()):
            continue
        label = _LINK.sub(r"\1", row[0])
        if not label.lower().startswith("claude") or not _in_effect(label, today):
            continue
        values = {name: _money(row[i]) for name, i in column.items()}
        if any(v is None for v in values.values()):
            continue
        rates, model = Rates(**values), _model_id(label)       # type: ignore[arg-type]
        retired = "retired" in label.lower()
        if _OVER.search(label):
            base = found.get(model)
            found[model] = PageModel(base.rates if base else rates, rates, retired)
        else:
            found[model] = PageModel(rates, found[model].long if model in found else None, retired)
    if not found:
        raise PriceCheckError("Anthropic's pricing page lists no Claude prices this code can read")
    return found


def _app_rates(price: model_prices.Price) -> Rates:
    return Rates(price.input, price.input * model_prices.WRITE_5M, price.input * model_prices.WRITE_1H,
                 price.cache_read, price.output)


def _relay_rates(five: tuple[float, float, float, float, float]) -> Rates:
    """The relay keeps input, output, cache read, 5-minute write and 1-hour write, in that order."""
    fresh, output, read, write_5m, write_1h = five
    return Rates(fresh, write_5m, write_1h, read, output)


def _differences(table: str, model: str, ours: Rates, page: Rates, band: str = "") -> list[dict]:
    return [{"table": table, "model": model, "band": band, "field": f, "ours": getattr(ours, f),
             "page": getattr(page, f)}
            for f in FIELDS if abs(getattr(ours, f) - getattr(page, f)) > 1e-9]


def compare(page: dict[str, PageModel]) -> dict:
    """What differs between the page and skillcheck's two lists."""
    differ: list[dict] = []
    for model, price in model_prices.PRICES.items():
        if model in page:
            differ += _differences("app", model, _app_rates(price), page[model].rates)
            long = page[model].long
            if price.long and long:
                differ += _differences("app", model, _app_rates(price.long), long, "long prompts")
    for model, five in relay.PRICES.items():
        if model in page:
            differ += _differences("relay", model, _relay_rates(five), page[model].rates)
    for model, (_, five) in relay.LONG_PROMPT.items():
        long = page[model].long if model in page else None
        if long:
            differ += _differences("relay", model, _relay_rates(five), long, "long prompts")
    known = set(model_prices.PRICES) | set(relay.PRICES)
    return {"differ": differ,
            "new_on_page": sorted(m for m, p in page.items() if m not in known and not p.retired),
            "gone_from_page": sorted(m for m in known if m not in page and not re.search(r"-\d{8}$", m)),
            "prices_as_of": model_prices.PRICES_AS_OF}


def check(today: date | None = None, read: Callable[[], str] | None = None) -> dict:
    """Read the page and compare. Raises PriceCheckError when the page can't be read or understood."""
    return {**compare(parse((read or fetch)(), today or date.today())), "page": PRICES_PAGE}
