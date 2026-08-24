from __future__ import annotations

import json
import re
from typing import Any

from bs4 import BeautifulSoup

from scraper.parsers.utils import parse_numeric

_AMALGAM_RE = re.compile(r"amalgam|merged|delisted", re.I)


def bse_code_to_anand_rathi_id(bse_code: str | int) -> str:
    """Anand Rathi stock ids are BSE codes with a leading 5 replaced by 1."""
    code = str(bse_code).strip()
    if len(code) == 6 and code.startswith("5") and code.isdigit():
        return "1" + code[1:]
    return code


def extract_bse_code(html: str, bse_url: str | None = None) -> str | None:
    """Pull a 6-digit BSE scrip code from screener HTML or a BSE URL."""
    haystacks = [bse_url or "", html or ""]
    for text in haystacks:
        m = re.search(
            r"bseindia\.com/stock-share-price/[^/]+/[^/]+/(\d{6})/",
            text,
            flags=re.I,
        )
        if m:
            return m.group(1)
        m = re.search(r"scripcode[=/](\d{6})", text, flags=re.I)
        if m:
            return m.group(1)
    return None


def slugify_company_name(name: str) -> str:
    s = (name or "").lower()
    for tok in (
        " limited",
        " ltd.",
        " ltd",
        " private",
        " pvt.",
        " pvt",
        " industries",
    ):
        # keep industries in slug when it is part of brand (Reliance Industries)
        if tok.strip() == "industries":
            continue
        s = s.replace(tok, "")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "stock"


def anand_rathi_peer_url(name: str, bse_code: str) -> str:
    return (
        f"https://anandrathi.com/stocks/{slugify_company_name(name)}"
        f"/peer-comparison/{bse_code_to_anand_rathi_id(bse_code)}"
    )


def parse_anand_rathi_peers_html(html: str) -> list[dict[str, Any]]:
    """
    Parse Anand Rathi peer-comparison page.

    Prefers the embedded ResultData JSON (Cocode/Coname/LTP); falls back to the
    HTML peer table. Rows marked amalgamated/merged are dropped.
    """
    peers = _parse_embedded_result_data(html)
    if not peers:
        peers = _parse_html_table(html)

    cleaned: list[dict[str, Any]] = []
    seen: set[str] = set()
    for rank, peer in enumerate(peers, start=1):
        name = (peer.get("name") or "").strip()
        if not name or _AMALGAM_RE.search(name):
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(
            {
                "rank": rank,
                "name": name,
                "cocode": peer.get("cocode"),
                "cmp": peer.get("cmp"),
                "change": peer.get("change"),
                "pct_change": peer.get("pct_change"),
                "source": "anand_rathi",
            }
        )
    # re-number after filtering
    for i, peer in enumerate(cleaned, start=1):
        peer["rank"] = i
    return cleaned


def _parse_embedded_result_data(html: str) -> list[dict[str, Any]]:
    marker = "Peers Companies Detail Exists"
    idx = html.find(marker)
    if idx < 0:
        # Some payloads only embed ResultData without the status marker.
        idx = html.find("ResultData")
        if idx < 0:
            return []
    window = html[idx : idx + 50000]
    m = re.search(r"ResultData\\*\"\s*:\s*\\*(\[)", window)
    if not m:
        return []
    start = idx + m.start(1)
    # If the match captured a backslash before [, move to the real bracket.
    if html[start] != "[":
        bracket = html.find("[", start)
        if bracket < 0:
            return []
        start = bracket
    depth = 0
    end = start
    for i, ch in enumerate(html[start:], start):
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                end = i + 1
                break
    try:
        raw = html[start:end]
        # Embedded inside a JS string: quotes are often backslash-escaped.
        if '\\"' in raw:
            raw = raw.replace('\\"', '"')
        rows = json.loads(raw)
    except json.JSONDecodeError:
        return []

    peers: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = row.get("Coname") or row.get("coName") or row.get("Name")
        if not name:
            continue
        peers.append(
            {
                "name": str(name).replace("&amp;", "&").strip(),
                "cocode": row.get("Cocode") or row.get("cocode"),
                "cmp": parse_numeric(row.get("LTP")),
                "change": parse_numeric(row.get("Change")),
                "pct_change": parse_numeric(row.get("Perchange")),
            }
        )
    return peers


def _parse_html_table(html: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "lxml")
    peers: list[dict[str, Any]] = []
    for table in soup.find_all("table"):
        headers = [th.get_text(" ", strip=True).lower() for th in table.find_all("th")]
        if not headers or "stock name" not in headers[0]:
            # still accept LTP tables
            if "ltp" not in " ".join(headers):
                continue
        for tr in table.find_all("tr"):
            tds = tr.find_all("td")
            if len(tds) < 2:
                continue
            name = tds[0].get_text(" ", strip=True)
            if not name or name.lower() == "stock name":
                continue
            peers.append(
                {
                    "name": name.replace("&amp;", "&"),
                    "cmp": parse_numeric(tds[1].get_text(" ", strip=True)),
                    "change": None,
                    "pct_change": parse_numeric(tds[2].get_text(" ", strip=True))
                    if len(tds) > 2
                    else None,
                }
            )
        if peers:
            break
    return peers
