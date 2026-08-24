from typing import Any

from bs4 import BeautifulSoup

from scraper.parsers.utils import extract_company_ids, parse_table


def parse_company_page(html: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "lxml")
    ids = extract_company_ids(html)

    name_el = soup.find("h1")
    name = name_el.get_text(strip=True) if name_el else None

    about_el = soup.select_one("#company-info .about p, #company-info .sub.about")
    if not about_el:
        about_el = soup.select_one("#company-info .about")
    about = about_el.get_text(" ", strip=True) if about_el else None

    links: dict[str, str] = {}
    for a in soup.select("#company-info a[href]"):
        label = a.get_text(strip=True).lower()
        href = a["href"]
        if label in {"website", "bse", "nse"}:
            links[label] = href

    ratios: dict[str, str] = {}
    for li in soup.select("#top-ratios li"):
        name_span = li.find("span", class_="name")
        if not name_span:
            continue
        key = name_span.get_text(strip=True)
        value_span = li.find("span", class_=lambda c: c and ("value" in c or "number" in c))
        if value_span:
            ratios[key] = value_span.get_text(" ", strip=True)
        else:
            remainder = li.get_text(" ", strip=True).replace(key, "", 1).strip()
            ratios[key] = remainder

    financial_sections = {}
    for section_id in ["quarters", "profit-loss", "balance-sheet", "cash-flow", "ratios", "shareholding"]:
        section = soup.find(id=section_id)
        if section:
            financial_sections[section_id] = parse_table(section)

    return {
        "name": name,
        "about": about,
        "links": links,
        "ratios": ratios,
        "financial_sections": financial_sections,
        **ids,
    }
