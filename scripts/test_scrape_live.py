"""Quick integration test without PostgreSQL — validates live screener.in scraping."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from scraper.client import ScreenerClient
from scraper.parsers.company import parse_company_page
from scraper.parsers.documents import parse_documents
from scraper.parsers.stock_universe import parse_stock_screen_page

SYMBOL = "GREENPANEL"


def main() -> None:
    client = ScreenerClient()
    path = client.company_page_path(SYMBOL)
    html = client.get_html(path)
    company = parse_company_page(html)
    docs = parse_documents(html)

    screen = client.get("/screens/357649/all-stocks/")
    universe = parse_stock_screen_page(screen.text)[:3]

    chart = {}
    if company.get("screener_id"):
        chart = client.get_json(f"/api/company/{company['screener_id']}/chart/")

    summary = {
        "symbol": SYMBOL,
        "name": company.get("name"),
        "screener_id": company.get("screener_id"),
        "ratio_count": len(company.get("ratios", {})),
        "ratios_sample": dict(list(company.get("ratios", {}).items())[:4]),
        "financial_sections": {
            k: {"periods": v.get("periods", [])[:4], "row_count": len(v.get("rows", []))}
            for k, v in company.get("financial_sections", {}).items()
        },
        "documents_count": len(docs),
        "documents_sample": docs[:3],
        "universe_sample": universe,
        "price_points": len(chart.get("datasets", [{}])[0].get("values", [])) if chart.get("datasets") else 0,
    }

    out = Path(__file__).parent / "scrape_test_output.json"
    out.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"\nWrote {out}")


if __name__ == "__main__":
    main()
