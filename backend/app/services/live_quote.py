"""Live CMP quotes — Yahoo Finance first, screener.in fallback."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import httpx

from scraper.client import ScreenerClient
from scraper.parsers.company import parse_company_page
from scraper.parsers.utils import parse_numeric

logger = logging.getLogger(__name__)

YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
YAHOO_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


def fetch_live_quote(symbol: str, *, cached_cmp: float | None = None) -> dict[str, Any]:
    """Return a live-ish CMP for an NSE/BSE symbol.

    Preference order:
      1. Yahoo Finance chart API (``.NS`` then ``.BO``)
      2. screener.in top-ratios Current Price
      3. last cached CMP from Postgres
    """
    symbol = symbol.upper().strip()
    errors: list[str] = []

    for suffix in (".NS", ".BO"):
        ticker = f"{symbol}{suffix}"
        try:
            quote = _yahoo_quote(ticker)
            if quote is not None:
                return {
                    "symbol": symbol,
                    "cmp": quote["cmp"],
                    "change": quote.get("change"),
                    "change_pct": quote.get("change_pct"),
                    "currency": quote.get("currency") or "INR",
                    "source": "yahoo",
                    "yahoo_ticker": ticker,
                    "as_of": quote.get("as_of") or datetime.now(timezone.utc).isoformat(),
                    "market_state": quote.get("market_state"),
                    "cached_cmp": cached_cmp,
                }
        except Exception as exc:
            errors.append(f"yahoo:{ticker}:{exc}")
            logger.debug("Yahoo quote failed for %s: %s", ticker, exc)

    try:
        cmp_val = _screener_cmp(symbol)
        if cmp_val is not None:
            return {
                "symbol": symbol,
                "cmp": cmp_val,
                "change": None,
                "change_pct": None,
                "currency": "INR",
                "source": "screener",
                "yahoo_ticker": None,
                "as_of": datetime.now(timezone.utc).isoformat(),
                "market_state": None,
                "cached_cmp": cached_cmp,
            }
    except Exception as exc:
        errors.append(f"screener:{exc}")
        logger.warning("Screener live CMP failed for %s: %s", symbol, exc)

    if cached_cmp is not None:
        return {
            "symbol": symbol,
            "cmp": cached_cmp,
            "change": None,
            "change_pct": None,
            "currency": "INR",
            "source": "cache",
            "yahoo_ticker": None,
            "as_of": datetime.now(timezone.utc).isoformat(),
            "market_state": None,
            "cached_cmp": cached_cmp,
            "warning": "Live quote unavailable; showing last scraped CMP",
            "errors": errors[:5],
        }

    raise RuntimeError(
        f"Could not fetch live CMP for {symbol}. Tried Yahoo (.NS/.BO) and screener.in."
    )


def _yahoo_quote(ticker: str) -> dict[str, Any] | None:
    url = YAHOO_CHART.format(ticker=ticker)
    with httpx.Client(timeout=12.0, headers={"User-Agent": YAHOO_UA}) as client:
        resp = client.get(url, params={"interval": "1m", "range": "1d"})
        resp.raise_for_status()
        payload = resp.json()

    result = (payload.get("chart") or {}).get("result") or []
    if not result:
        return None
    meta = result[0].get("meta") or {}
    price = meta.get("regularMarketPrice")
    if price is None:
        price = meta.get("postMarketPrice") or meta.get("chartPreviousClose")
    if price is None:
        return None

    prev = meta.get("previousClose") or meta.get("chartPreviousClose")
    change = None
    change_pct = None
    if prev not in (None, 0):
        change = float(price) - float(prev)
        change_pct = (change / float(prev)) * 100.0

    as_of = None
    ts = meta.get("regularMarketTime")
    if isinstance(ts, (int, float)):
        as_of = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()

    return {
        "cmp": round(float(price), 2),
        "change": round(change, 2) if change is not None else None,
        "change_pct": round(change_pct, 2) if change_pct is not None else None,
        "currency": meta.get("currency"),
        "as_of": as_of,
        "market_state": meta.get("marketState"),
    }


def _screener_cmp(symbol: str) -> float | None:
    client = ScreenerClient()
    path = client.company_page_path(symbol)
    html = client.get_html(path, referer=f"{client.settings.scraper.base_url}/")
    parsed = parse_company_page(html)
    ratios = parsed.get("ratios") or {}
    for key, value in ratios.items():
        if key.lower() in {"current price", "cmp"}:
            return parse_numeric(value)
    return None
