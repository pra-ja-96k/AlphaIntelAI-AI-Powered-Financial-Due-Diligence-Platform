from __future__ import annotations

import re
from typing import Any


def parse_numeric(value: str | None) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = value.strip()
    if not text or text in {"-", "—", "NA", "N/A"}:
        return None
    negative = text.startswith("(") and text.endswith(")")
    text = text.strip("()")
    text = text.replace(",", "").replace("₹", "").replace("%", "").strip()
    # Screener uses values like "₹ 4,26,938 Cr." — strip unit suffixes.
    text = re.sub(r"(?i)\s*(cr\.?|crores?|lakhs?|lacs?)\s*$", "", text).strip()
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        m = re.search(r"-?\d+(?:\.\d+)?", text)
        if not m:
            return None
        number = float(m.group(0))
    return -number if negative else number


def sanitize_db_text(value: str | None, *, max_len: int | None = None) -> str | None:
    """Strip NUL bytes and control chars that PostgreSQL rejects in text fields."""
    if value is None:
        return None
    if not isinstance(value, str):
        value = str(value)
    # Postgres text cannot contain \\x00
    cleaned = value.replace("\x00", "")
    # Drop other non-printable controls except tab/newline/carriage-return
    cleaned = re.sub(r"[\x01-\x08\x0b\x0c\x0e-\x1f]", "", cleaned)
    cleaned = cleaned.strip()
    if max_len is not None and len(cleaned) > max_len:
        cleaned = cleaned[:max_len]
    return cleaned or None


def parse_table(section_soup) -> dict[str, Any]:
    """Parse a screener.in financial table into metric -> period -> value."""
    table = section_soup.find("table")
    if not table:
        return {"periods": [], "rows": []}

    header_cells = table.find("tr").find_all(["th", "td"])
    periods = [cell.get_text(strip=True) for cell in header_cells[1:]]

    rows: list[dict[str, Any]] = []
    for tr in table.find_all("tr")[1:]:
        cells = tr.find_all(["th", "td"])
        if not cells:
            continue
        metric = cells[0].get_text(strip=True)
        if not metric:
            continue
        values: dict[str, str] = {}
        numerics: dict[str, float | None] = {}
        for period, cell in zip(periods, cells[1:]):
            raw = cell.get_text(strip=True)
            values[period] = raw
            numerics[period] = parse_numeric(raw)
        rows.append({"metric": metric, "values": values, "numeric_values": numerics})

    return {"periods": periods, "rows": rows}


def extract_company_ids(html: str) -> dict[str, int | None]:
    screener_id = None
    warehouse_id = None

    m = re.search(r'data-warehouse-id="(\d+)"', html)
    if m:
        warehouse_id = int(m.group(1))

    for pattern in [
        r"/announcements/recent/(\d+)/",
        r"/concalls/add-(\d+)/",
        r"/api/company/(\d+)/chart/",
    ]:
        m = re.search(pattern, html)
        if m:
            screener_id = int(m.group(1))
            break

    return {"screener_id": screener_id, "warehouse_id": warehouse_id}


def extract_symbol_from_url(url: str) -> str | None:
    m = re.search(r"/company/([^/]+)/?", url)
    return m.group(1).upper() if m else None
