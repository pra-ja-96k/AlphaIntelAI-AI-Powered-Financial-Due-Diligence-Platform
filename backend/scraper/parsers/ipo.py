"""Parse Screener.in IPO list pages (recent / upcoming)."""

from __future__ import annotations

import logging
import re
from typing import Any

from bs4 import BeautifulSoup

from scraper.parsers.utils import parse_numeric

logger = logging.getLogger(__name__)

IPO_PATHS = {
    "recent": "/ipo/recent/",
    "upcoming": "/ipo/upcoming/",
    "home": "/ipo/",
}


def _clean_money(text: str) -> float | None:
    return parse_numeric(text)


def _clean_pct(text: str) -> float | None:
    if not text:
        return None
    m = re.search(r"(-?\d+(?:\.\d+)?)\s*%?", text.replace(",", ""))
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def parse_ipo_table(html: str, *, list_type: str) -> list[dict[str, Any]]:
    """Parse Screener IPO HTML table into structured rows."""
    soup = BeautifulSoup(html or "", "lxml")
    table = soup.find("table")
    if not table:
        return []

    headers = [
        th.get_text(" ", strip=True).lower()
        for th in table.find_all("th")
    ]
    rows: list[dict[str, Any]] = []

    for tr in table.find_all("tr"):
        cells = tr.find_all("td")
        if len(cells) < 3:
            continue
        link = cells[0].find("a")
        name = (link.get_text(" ", strip=True) if link else cells[0].get_text(" ", strip=True)) or ""
        href = (link.get("href") if link else "") or ""
        symbol = ""
        m = re.search(r"/company/([^/]+)/", href)
        if m:
            symbol = m.group(1).upper()

        # Map by header when possible, else positional
        values = [c.get_text(" ", strip=True) for c in cells]
        by_h: dict[str, str] = {}
        for i, h in enumerate(headers):
            if i < len(values):
                by_h[h] = values[i]

        listing_date = (
            by_h.get("listing date")
            or by_h.get("open")
            or by_h.get("close")
            or (values[1] if len(values) > 1 else "")
        )
        mcap = _clean_money(
            by_h.get("ipo mcap rs. cr")
            or by_h.get("ipo mcap")
            or by_h.get("issue size")
            or (values[2] if len(values) > 2 else "")
        )
        ipo_price = _clean_money(
            by_h.get("ipo price") or by_h.get("price") or (values[3] if len(values) > 3 else "")
        )
        current_price = _clean_money(
            by_h.get("current price") or (values[4] if len(values) > 4 else "")
        )
        change_pct = _clean_pct(
            by_h.get("% change") or by_h.get("change") or (values[5] if len(values) > 5 else "")
        )

        if not name:
            continue
        rows.append(
            {
                "name": name,
                "symbol": symbol or None,
                "screener_url": href or None,
                "listing_date": listing_date or None,
                "ipo_mcap_cr": mcap,
                "ipo_price": ipo_price,
                "current_price": current_price,
                "listing_gain_pct": change_pct,
                "list_type": list_type,
            }
        )
    return rows
