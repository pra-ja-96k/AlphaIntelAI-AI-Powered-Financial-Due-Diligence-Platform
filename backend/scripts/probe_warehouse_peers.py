"""Probe warehouse_id peers HTML fragment."""
from __future__ import annotations

from scraper.client import ScreenerClient
from scraper.parsers.company import parse_company_page


def main() -> None:
    client = ScreenerClient()
    html = client.get_html("/company/TARACHAND/consolidated/", referer="https://www.screener.in/")
    parsed = parse_company_page(html)
    wid = parsed.get("warehouse_id")
    print("warehouse_id", wid)
    if not wid:
        return
    resp = client.get(
        f"/api/company/{wid}/peers/",
        # referer needed sometimes
    )
    # ScreenerClient.get doesn't take referer - use get_html style via session
    print("status", resp.status_code, resp.headers.get("content-type"))
    text = resp.text
    print(text[:2000])


if __name__ == "__main__":
    main()
