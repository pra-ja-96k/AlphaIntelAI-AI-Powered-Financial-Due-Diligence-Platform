"""Parse TARACHAND peers table from screener warehouse API."""
from __future__ import annotations

import json
import re
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from scraper.client import ScreenerClient
from scraper.parsers.company import parse_company_page
from scraper.parsers.utils import parse_numeric


def parse_peers_html(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    table = soup.find("table")
    if not table:
        return {"peers": [], "median": None, "columns": []}

    header_cells = table.select("tr th")
    columns = [th.get_text(" ", strip=True) for th in header_cells]
    # Clean multi-line headers like "CMP Rs."
    columns = [re.sub(r"\s+", " ", c).strip() for c in columns]

    peers = []
    median = None
    for tr in table.select("tr"):
        tds = tr.find_all("td")
        if not tds:
            continue
        texts = [td.get_text(" ", strip=True) for td in tds]
        # Map by column when lengths match
        row = {}
        for i, col in enumerate(columns):
            if i < len(texts):
                row[col] = texts[i]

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
            "cmp": parse_numeric(row.get("CMP Rs.") or row.get("CMP")),
            "pe": parse_numeric(row.get("P/E")),
            "market_cap_cr": parse_numeric(row.get("Mar Cap Rs.Cr.") or row.get("Mar Cap")),
            "dividend_yield": parse_numeric(row.get("Div Yld %") or row.get("Div Yld")),
            "raw": {k: v for k, v in row.items() if k},
        }
        if sno.lower() in {"", "median", "average"} or name.lower() in {"median", "average"}:
            median = payload
        elif symbol:
            peers.append(payload)
        else:
            # unnamed median sometimes has blank sno
            if "median" in name.lower() or sno.lower() == "median":
                median = payload

    return {"columns": columns, "peers": peers, "median": median}


def main() -> None:
    client = ScreenerClient()
    html = client.get_html("/company/TARACHAND/consolidated/", referer="https://www.screener.in/")
    parsed = parse_company_page(html)
    wid = parsed.get("warehouse_id")
    resp = client.get(f"/api/company/{wid}/peers/")
    result = parse_peers_html(resp.text)
    print("columns", result["columns"])
    print("peer_count", len(result["peers"]))
    print("first3", json.dumps(result["peers"][:3], indent=2, default=str)[:1200])
    print("median", json.dumps(result["median"], indent=2, default=str)[:800])


if __name__ == "__main__":
    main()
