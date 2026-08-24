from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup

from scraper.parsers.utils import parse_numeric


def parse_peers_html(html: str) -> dict[str, Any]:
    """Parse screener.in /api/company/{warehouse_id}/peers/ HTML fragment."""
    soup = BeautifulSoup(html, "lxml")
    table = soup.find("table")
    if not table:
        return {"peers": [], "median": None, "columns": [], "industry_peer_count": None}

    header_cells = table.select("tr th")
    columns = [re.sub(r"\s+", " ", th.get_text(" ", strip=True)).strip() for th in header_cells]

    peers: list[dict[str, Any]] = []
    median: dict[str, Any] | None = None
    industry_peer_count: int | None = None

    for tr in table.select("tr"):
        tds = tr.find_all("td")
        if not tds:
            continue

        texts = [td.get_text(" ", strip=True) for td in tds]
        row_map: dict[str, str] = {}
        for i, col in enumerate(columns):
            if i < len(texts):
                row_map[col] = texts[i]

        name_cell = tds[1] if len(tds) > 1 else tds[0]
        link = name_cell.find("a", href=True)
        name = name_cell.get_text(" ", strip=True)
        symbol = None
        if link:
            m = re.search(r"/company/([^/]+)/", link["href"])
            if m:
                symbol = m.group(1).upper()

        sno = texts[0] if texts else ""
        payload = {
            "s_no": sno,
            "name": name,
            "symbol": symbol,
            "cmp": _col(row_map, "CMP Rs.", "CMP"),
            "pe": _col(row_map, "P/E"),
            "market_cap_cr": _col(row_map, "Mar Cap Rs.Cr.", "Mar Cap"),
            "dividend_yield": _col(row_map, "Div Yld %", "Div Yld"),
            "np_qtr": _col(row_map, "NP Qtr Rs.Cr.", "NP Qtr"),
            "qtr_profit_var": _col(row_map, "Qtr Profit Var %", "Qtr Profit Var"),
            "sales_qtr": _col(row_map, "Sales Qtr Rs.Cr.", "Sales Qtr"),
            "qtr_sales_var": _col(row_map, "Qtr Sales Var %", "Qtr Sales Var"),
            "roce": _col(row_map, "ROCE %", "ROCE"),
        }

        name_l = name.lower()
        sno_l = sno.lower().strip(".")
        if "median" in name_l or sno_l == "median":
            median = payload
            count_m = re.search(r"(\d+)\s*co", name_l)
            if count_m:
                industry_peer_count = int(count_m.group(1))
            continue

        if symbol:
            # rank from "1." / "2."
            rank_m = re.search(r"(\d+)", sno)
            payload["rank"] = int(rank_m.group(1)) if rank_m else len(peers) + 1
            peers.append(payload)

    return {
        "columns": columns,
        "peers": peers,
        "median": median,
        "industry_peer_count": industry_peer_count,
    }


def _col(row_map: dict[str, str], *keys: str) -> float | None:
    for key in keys:
        if key in row_map:
            return parse_numeric(row_map[key])
    return None
