"""Dump industry labels from peers fragment if present."""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

from scraper.client import ScreenerClient
from scraper.parsers.company import parse_company_page


def main() -> None:
    client = ScreenerClient()
    page = client.get_html("/company/TARACHAND/consolidated/", referer="https://www.screener.in/")
    # industry links on company page
    soup = BeautifulSoup(page, "lxml")
    for a in soup.select("a[href*='industry'], a[href*='/sectors/'], #peers a"):
        href = a.get("href", "")
        text = a.get_text(" ", strip=True)
        if text and ("industry" in href or "sector" in href or "peer" in href.lower()):
            print("link", text, href)

    # company info area
    info = soup.select_one("#company-info")
    if info:
        print("info snippet:", info.get_text(" | ", strip=True)[:500])

    wid = parse_company_page(page).get("warehouse_id")
    frag = client.get(f"/api/company/{wid}/peers/").text
    for m in re.finditer(r"industry[^\"'<]{0,80}|sector[^\"'<]{0,80}|Median[^<]{0,40}", frag, re.I):
        print("frag", m.group(0)[:100])


if __name__ == "__main__":
    main()
