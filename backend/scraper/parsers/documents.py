from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Any

from bs4 import BeautifulSoup


def parse_documents(html: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "lxml")
    documents: list[dict[str, Any]] = []

    docs_section = soup.find(id="documents")
    if not docs_section:
        return documents

    category_map = {
        "annual-reports": "annual_report",
        "credit-ratings": "credit_rating",
        "concalls": "concall",
    }

    for block in docs_section.select(".documents"):
        classes = block.get("class", [])
        doc_type = "announcement"
        for cls, mapped in category_map.items():
            if cls in classes:
                doc_type = mapped
                break

        for item in block.select("ul.list-links li"):
            anchor = item.find("a", href=True)
            if not anchor:
                continue
            title = anchor.get_text(" ", strip=True)
            # Drop nested meta line from the title when present.
            meta_el = anchor.find(class_=lambda c: c and "smaller" in c)
            if meta_el:
                meta_text = meta_el.get_text(" ", strip=True)
                if meta_text and title.endswith(meta_text):
                    title = title[: -len(meta_text)].strip()
            meta = meta_el.get_text(" ", strip=True) if meta_el else None
            title = title.replace("\x00", "").strip()
            meta = meta.replace("\x00", "").strip() if meta else None
            financial_year = None
            if doc_type == "annual_report" and "Financial Year" in title:
                financial_year = title.replace("Financial Year", "").strip()
            date_text = _document_date_text(item, anchor, doc_type)
            document_date = _parse_document_date(date_text)
            fiscal_period = (
                f"FY{financial_year[-2:]}"
                if financial_year
                else _indian_fiscal_quarter(document_date)
            )

            documents.append(
                {
                    "doc_type": doc_type,
                    "title": title,
                    "url": anchor["href"],
                    "meta": meta,
                    "financial_year": financial_year,
                    "document_date": document_date,
                    "fiscal_period": fiscal_period,
                    "source": _infer_source(anchor["href"], meta),
                }
            )

    return documents


def _document_date_text(item, anchor, doc_type: str) -> str | None:
    """Return the visible Screener date/period associated with a document."""
    if doc_type == "concall":
        period_el = item.select_one(".nowrap")
        return period_el.get_text(" ", strip=True) if period_el else None
    meta_el = anchor.find(class_=lambda c: c and "smaller" in c)
    return meta_el.get_text(" ", strip=True) if meta_el else None


def _parse_document_date(
    text: str | None, *, current_year: int | None = None
) -> date | None:
    """Parse Screener labels such as 'May 2026' or '2 Jul from crisil'."""
    if not text:
        return None
    cleaned = re.sub(r"\s+from\s+.+$", "", text.strip(), flags=re.IGNORECASE)
    date_prefix = re.match(
        r"^(\d{1,2}\s+[A-Za-z]+\s+\d{4}|\d{1,2}\s+[A-Za-z]+|[A-Za-z]+\s+\d{4})",
        cleaned,
    )
    if date_prefix:
        cleaned = date_prefix.group(1)
    year = current_year or datetime.now(timezone.utc).year
    candidates = (
        (cleaned, "%d %b %Y"),
        (cleaned, "%d %B %Y"),
        (cleaned, "%b %Y"),
        (cleaned, "%B %Y"),
        (f"{cleaned} {year}", "%d %b %Y"),
        (f"{cleaned} {year}", "%d %B %Y"),
    )
    for candidate, fmt in candidates:
        try:
            return datetime.strptime(candidate, fmt).date()
        except ValueError:
            continue
    return None


def _indian_fiscal_quarter(document_date: date | None) -> str | None:
    """Map a document date to India's April–March fiscal quarter."""
    if not document_date:
        return None
    quarter = ((document_date.month - 4) % 12) // 3 + 1
    fiscal_year_end = (
        document_date.year + 1
        if document_date.month >= 4
        else document_date.year
    )
    return f"Q{quarter} FY{fiscal_year_end % 100:02d}"


def _infer_source(url: str, meta: str | None) -> str | None:
    lowered = (url + " " + (meta or "")).lower()
    if "bseindia" in lowered or "from bse" in lowered:
        return "bse"
    if "nseindia" in lowered or "from nse" in lowered:
        return "nse"
    if "icra" in lowered:
        return "icra"
    if "care" in lowered or "careratings" in lowered:
        return "care"
    return None
