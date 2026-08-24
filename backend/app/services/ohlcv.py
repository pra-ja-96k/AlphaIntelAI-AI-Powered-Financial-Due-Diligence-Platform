"""OHLCV / candlestick data from Yahoo Finance for NSE/BSE symbols."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import httpx

logger = logging.getLogger(__name__)

YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
YAHOO_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

ALLOWED_INTERVALS = {"1m", "5m", "15m", "30m", "60m", "1d", "1wk", "1mo"}
ALLOWED_RANGES = {"1d", "5d", "1mo", "3mo", "6mo", "1y", "2y", "5y", "10y", "ytd", "max"}


def fetch_ohlcv(
    symbol: str,
    *,
    interval: str = "1d",
    range_: str = "1y",
) -> dict[str, Any]:
    """Return OHLCV candles for charting."""
    symbol = symbol.upper().strip()
    interval = (interval or "1d").lower()
    range_ = (range_ or "1y").lower()
    if interval not in ALLOWED_INTERVALS:
        raise ValueError(f"Unsupported interval '{interval}'. Allowed: {sorted(ALLOWED_INTERVALS)}")
    if range_ not in ALLOWED_RANGES:
        raise ValueError(f"Unsupported range '{range_}'. Allowed: {sorted(ALLOWED_RANGES)}")

    errors: list[str] = []
    for suffix in (".NS", ".BO"):
        ticker = f"{symbol}{suffix}"
        try:
            candles = _yahoo_ohlcv(ticker, interval=interval, range_=range_)
            if candles:
                return {
                    "symbol": symbol,
                    "yahoo_ticker": ticker,
                    "interval": interval,
                    "range": range_,
                    "currency": candles.get("currency") or "INR",
                    "exchange": candles.get("exchange"),
                    "count": len(candles["bars"]),
                    "bars": candles["bars"],
                    "as_of": datetime.now(timezone.utc).isoformat(),
                }
        except Exception as exc:
            errors.append(f"{ticker}:{exc}")
            logger.debug("Yahoo OHLCV failed for %s: %s", ticker, exc)

    raise RuntimeError(
        f"Could not fetch OHLCV for {symbol} (interval={interval}, range={range_}). "
        f"Tried Yahoo .NS/.BO. Errors: {'; '.join(errors[:3])}"
    )


def _yahoo_ohlcv(ticker: str, *, interval: str, range_: str) -> dict[str, Any] | None:
    url = YAHOO_CHART.format(ticker=ticker)
    with httpx.Client(timeout=25.0, headers={"User-Agent": YAHOO_UA}) as client:
        resp = client.get(url, params={"interval": interval, "range": range_})
        resp.raise_for_status()
        payload = resp.json()

    result = (payload.get("chart") or {}).get("result") or []
    if not result:
        return None
    block = result[0]
    meta = block.get("meta") or {}
    timestamps = block.get("timestamp") or []
    quote = ((block.get("indicators") or {}).get("quote") or [{}])[0]
    opens = quote.get("open") or []
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    closes = quote.get("close") or []
    volumes = quote.get("volume") or []

    bars: list[dict[str, Any]] = []
    for i, ts in enumerate(timestamps):
        o = _num(opens, i)
        h = _num(highs, i)
        l = _num(lows, i)
        c = _num(closes, i)
        if None in (o, h, l, c):
            continue
        bars.append(
            {
                "time": int(ts),
                "iso": datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat(),
                "open": round(float(o), 4),
                "high": round(float(h), 4),
                "low": round(float(l), 4),
                "close": round(float(c), 4),
                "volume": int(_num(volumes, i) or 0),
            }
        )
    if not bars:
        return None
    return {
        "bars": bars,
        "currency": meta.get("currency"),
        "exchange": meta.get("exchangeName") or meta.get("fullExchangeName"),
    }


def _num(series: list, idx: int) -> float | None:
    if idx >= len(series):
        return None
    val = series[idx]
    if val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None
