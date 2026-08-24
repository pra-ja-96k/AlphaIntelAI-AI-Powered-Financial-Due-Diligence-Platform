"""Probe screener.in peers endpoints for TARACHAND."""
from __future__ import annotations

import json
import re

from bs4 import BeautifulSoup

from scraper.client import ScreenerClient
from scraper.parsers.company import parse_company_page


def main() -> None:
    client = ScreenerClient()
    path = "/company/TARACHAND/consolidated/"
    html = client.get_html(path, referer="https://www.screener.in/")
    soup = BeautifulSoup(html, "lxml")
    ph = soup.find(id="peers-table-placeholder")
    print("placeholder", getattr(ph, "attrs", None))

    parsed = parse_company_page(html)
    print("parsed ids", parsed.get("screener_id"), parsed.get("warehouse_id"))

    # Search API for screener company id
    search = client.search_company("TARACHAND", limit=3)
    print("search", json.dumps(search, indent=2)[:800])
    cid = None
    if search:
        cid = search[0].get("id")
    cid = cid or parsed.get("screener_id") or parsed.get("warehouse_id")
    print("using cid", cid)

    # Look for peer-related URLs in HTML
    for m in re.finditer(r"[^\s\"']*peer[^\s\"']{0,60}", html, re.I):
        s = m.group(0)
        if "http" in s or "api" in s or "/" in s:
            print("html peer ref:", s[:120])

    if not cid:
        return

    endpoints = [
        f"/api/company/{cid}/peers/",
        f"/api/company/{cid}/peers/?limit=12",
        f"/company/{cid}/peers/",
        f"/api/company/{cid}/peer/",
    ]
    for ep in endpoints:
        try:
            resp = client.get(ep)
            ctype = resp.headers.get("content-type", "")
            print("\n", ep, resp.status_code, ctype)
            print(resp.text[:600].replace("\n", " "))
        except Exception as exc:
            print("\n", ep, "ERR", exc)


if __name__ == "__main__":
    main()
