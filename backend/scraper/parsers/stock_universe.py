from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup

from scraper.parsers.utils import extract_symbol_from_url


def parse_stock_screen_page(html: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "lxml")
    table = soup.find("table")
    if not table:
        return []

    rows = table.find_all("tr")
    if len(rows) < 2:
        return []

    header = [cell.get_text(strip=True) for cell in rows[0].find_all(["th", "td"])]
    companies: list[dict[str, Any]] = []

    for tr in rows[1:]:
        cells = tr.find_all(["th", "td"])
        if not cells:
            continue
        values = [cell.get_text(strip=True) for cell in cells]
        row_data = dict(zip(header, values))
        link = tr.find("a", href=True)
        symbol = extract_symbol_from_url(link["href"]) if link else None
        companies.append(
            {
                "symbol": symbol,
                "name": row_data.get("Name"),
                "cmp": row_data.get("CMPRs.") or row_data.get("CMP Rs."),
                "pe": row_data.get("P/E"),
                "market_cap_cr": row_data.get("Mar CapRs.Cr.") or row_data.get("Mar Cap Rs.Cr."),
                "dividend_yield": row_data.get("Div Yld%") or row_data.get("Div Yld %"),
                "screener_url": link["href"] if link else None,
            }
        )

    return [c for c in companies if c.get("symbol")]


def parse_stock_screen_max_page(html: str) -> int | None:
    """Read the highest page number from screener.in pagination links."""
    soup = BeautifulSoup(html, "lxml")
    page_numbers: list[int] = []
    for anchor in soup.select(".pagination a"):
        text = anchor.get_text(strip=True)
        if text.isdigit():
            page_numbers.append(int(text))
        href = anchor.get("href") or ""
        match = re.search(r"[?&]page=(\d+)", href)
        if match:
            page_numbers.append(int(match.group(1)))
    return max(page_numbers) if page_numbers else None


def page_signature(companies: list[dict[str, Any]]) -> tuple[str, ...]:
    """Unique symbol tuple used to detect repeated pages."""
    return tuple(c["symbol"] for c in companies if c.get("symbol"))
