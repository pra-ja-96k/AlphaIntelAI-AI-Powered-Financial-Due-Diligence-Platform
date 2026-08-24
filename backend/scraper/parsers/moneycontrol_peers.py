from __future__ import annotations

import json
import logging
import math
import re
from typing import Any
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

from scraper.parsers.utils import parse_numeric

logger = logging.getLogger(__name__)

_MC_SEARCH = "https://www.moneycontrol.com/mccode/common/autosuggestion_solr.php"
_MC_COMPARE = "https://www.moneycontrol.com/markets/compare/{slug}-peers-comparison-{sc_id}/"
_MC_WIDGET = (
    "https://www.moneycontrol.com/markets/compare/peer/widget/"
    "{slug}-peers-comparison-{sc_id}"
)


def search_moneycontrol_company(symbol: str, *, session: requests.Session | None = None, timeout: int = 30) -> dict[str, Any] | None:
    """Resolve NSE/BSE symbol to Moneycontrol sc_id + quote URL via autosuggest."""
    symbol = (symbol or "").upper().strip()
    if not symbol:
        return None
    http = session or requests.Session()
    try:
        resp = http.get(
            _MC_SEARCH,
            params={"query": symbol, "type": "1", "format": "json"},
            timeout=timeout,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        logger.warning("Moneycontrol search failed for %s: %s", symbol, exc)
        return None
    if not isinstance(data, list) or not data:
        return None

    chosen = None
    for row in data:
        text = row.get("pdt_dis_nm") or ""
        if re.search(rf"\b{re.escape(symbol)}\b", text, flags=re.I):
            chosen = row
            break
    chosen = chosen or data[0]
    sc_id = chosen.get("sc_id")
    link = chosen.get("link_src") or ""
    if not sc_id or not link:
        return None
    return {
        "sc_id": sc_id,
        "link_src": link,
        "name": chosen.get("name") or chosen.get("stock_name"),
        "sector": chosen.get("sc_sector"),
        "symbol": symbol,
    }


def moneycontrol_slug_candidates(link_src: str, symbol: str, name: str | None = None) -> list[str]:
    """Build likely Moneycontrol compare-page slugs."""
    slugs: list[str] = []
    path = urlparse(link_src or "").path.strip("/")
    parts = [p for p in path.split("/") if p]
    # .../sector/<slug>/<scId>
    if len(parts) >= 2:
        slugs.append(parts[-2])

    sym = (symbol or "").lower()
    if sym:
        slugs.append(sym)

    if name:
        cleaned = re.sub(r"[^a-z0-9]+", "", name.lower())
        if cleaned:
            slugs.append(cleaned)
        # first significant token(s)
        tokens = [t for t in re.split(r"[^a-z0-9]+", name.lower()) if t and t not in {"ltd", "limited", "the", "and"}]
        if tokens:
            slugs.append(tokens[0])
            if len(tokens) >= 2:
                slugs.append("-".join(tokens[:2]))
                slugs.append("".join(tokens[:2]))

    # unique preserve order
    out: list[str] = []
    seen: set[str] = set()
    for s in slugs:
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def fetch_moneycontrol_peers(
    symbol: str,
    *,
    session: requests.Session | None = None,
    timeout: int = 45,
) -> dict[str, Any]:
    """
    Fetch Moneycontrol sector peer list for a symbol.

    Returns {sector, subject, peers:[{name, stock_name, mcap, rank, sc_id, slug}]}
    """
    http = session or requests.Session()
    meta = search_moneycontrol_company(symbol, session=http, timeout=timeout)
    if not meta:
        return {"sector": None, "subject": None, "peers": []}

    sc_id = meta["sc_id"]
    headers = {"User-Agent": "Mozilla/5.0", "Accept-Language": "en-IN,en;q=0.9"}
    html = ""
    used_url = ""
    for slug in moneycontrol_slug_candidates(meta["link_src"], symbol, meta.get("name")):
        for template in (_MC_COMPARE, _MC_WIDGET):
            url = template.format(slug=slug, sc_id=sc_id)
            try:
                resp = http.get(url, headers=headers, timeout=timeout)
                if resp.status_code != 200:
                    continue
                if "peersLanding" not in resp.text and "__NEXT_DATA__" not in resp.text:
                    continue
                html = resp.text
                used_url = str(resp.url)
                break
            except Exception as exc:
                logger.debug("Moneycontrol peer URL failed %s: %s", url, exc)
        if html:
            break

    if not html:
        logger.warning("Moneycontrol peers page not found for %s (sc_id=%s)", symbol, sc_id)
        return {"sector": meta.get("sector"), "subject": None, "peers": [], "sc_id": sc_id}

    parsed = parse_moneycontrol_peers_html(html)
    parsed["sc_id"] = sc_id
    parsed["source_url"] = used_url
    parsed["meta_sector"] = meta.get("sector")
    return parsed


def parse_moneycontrol_peers_html(html: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "lxml")
    # Widget pages embed JSON in a bare script; full pages use __NEXT_DATA__.
    payload = None
    nd = soup.find("script", id="__NEXT_DATA__")
    if nd and nd.string:
        try:
            payload = json.loads(nd.string)
        except json.JSONDecodeError:
            payload = None
    if payload is None:
        for script in soup.find_all("script"):
            txt = (script.string or "").strip()
            if not txt.startswith("{") or "peersData" not in txt:
                continue
            try:
                payload = json.loads(txt)
                break
            except json.JSONDecodeError:
                continue
    if not payload:
        return {"sector": None, "subject": None, "peers": []}

    peers_data = (
        payload.get("props", {}).get("pageProps", {}).get("peersData")
        if isinstance(payload, dict)
        else None
    )
    if not isinstance(peers_data, dict):
        return {"sector": None, "subject": None, "peers": []}

    landing = peers_data.get("peersLanding") or {}
    rows = landing.get("list") or []
    subject_symbol = (peers_data.get("graphSymbol") or peers_data.get("stockName") or "").upper()
    peers: list[dict[str, Any]] = []
    subject: dict[str, Any] | None = None
    for row in rows:
        if not isinstance(row, dict):
            continue
        stock_name = (row.get("stockName") or "").strip()
        mcap = parse_numeric(str(row.get("mcap")).replace(",", "") if row.get("mcap") is not None else None)
        item = {
            "name": stock_name,
            "stock_name": stock_name,
            "sc_id": row.get("scId") or row.get("sc_id"),
            "mcap": mcap,
            "rank": parse_numeric(row.get("rank")),
            "slug": row.get("slug"),
            "source": "moneycontrol",
        }
        # Subject often uses NSE symbol as stockName (TARACHAND) or short name (Infosys)
        if subject_symbol and stock_name.upper() == subject_symbol:
            subject = item
            continue
        peers.append(item)

    return {
        "sector": peers_data.get("sectorName") or peers_data.get("industrySlug"),
        "subject": subject,
        "subject_symbol": subject_symbol or None,
        "peers": peers,
        "stock_slug": peers_data.get("stockSlug"),
    }


def rank_peers_by_mcap_proximity(
    peers: list[dict[str, Any]],
    subject_mcap: float | None,
    *,
    top_k: int = 8,
    max_ratio: float = 12.0,
    min_ratio: float = 1.0 / 12.0,
) -> list[dict[str, Any]]:
    """
    Prefer peers closest in market-cap to the subject.

    Drops extreme size outliers when enough near-sized peers exist.
    """
    if not peers:
        return []

    def _mcap(p: dict[str, Any]) -> float | None:
        v = p.get("market_cap_cr")
        if v is None:
            v = p.get("mcap")
        try:
            return float(v) if v is not None else None
        except (TypeError, ValueError):
            return None

    scored: list[tuple[float, dict[str, Any]]] = []
    for peer in peers:
        mcap = _mcap(peer)
        if mcap is None or mcap <= 0:
            scored.append((999.0, peer))
            continue
        if subject_mcap and subject_mcap > 0:
            ratio = mcap / subject_mcap
            dist = abs(math.log(mcap) - math.log(subject_mcap))
            scored.append((dist, peer))
        else:
            scored.append((0.0, peer))

    scored.sort(key=lambda x: x[0])

    if subject_mcap and subject_mcap > 0:
        in_band = [
            peer
            for dist, peer in scored
            if (_mcap(peer) or 0) > 0
            and min_ratio <= (_mcap(peer) or 0) / subject_mcap <= max_ratio
        ]
        if len(in_band) >= 2:
            chosen = in_band[:top_k]
        else:
            chosen = [peer for _, peer in scored[:top_k]]
    else:
        chosen = [peer for _, peer in scored[:top_k]]

    for i, peer in enumerate(chosen, start=1):
        peer = dict(peer)
        peer["rank"] = i
        chosen[i - 1] = peer
    return chosen
