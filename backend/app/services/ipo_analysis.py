"""IPO desk: list recent/upcoming IPOs + AI subscribe / avoid / wait guidance."""

from __future__ import annotations

import json
import logging
import re
from typing import Any
from xml.etree import ElementTree

import httpx
from sqlalchemy import select

from app.llm import get_chat_llm
from app.news.fetcher import GOOGLE_NEWS_RSS
from scraper.client import ScreenerClient
from scraper.db.models import Company, CompanyRatio, FinancialMetric, NewsArticle
from scraper.db.session import get_session_factory
from scraper.parsers.ipo import IPO_PATHS, parse_ipo_table
from scraper.parsers.utils import sanitize_db_text

logger = logging.getLogger(__name__)

_JSON_RE = re.compile(r"\{[\s\S]*\}")
VALID_IPO_ACTIONS = frozenset({"SUBSCRIBE", "AVOID", "WAIT"})


class IpoService:
    def list_ipos(self, *, kind: str = "recent", limit: int = 40) -> dict[str, Any]:
        kind = (kind or "recent").lower()
        if kind not in {"recent", "upcoming", "all"}:
            kind = "recent"
        client = ScreenerClient()
        items: list[dict[str, Any]] = []
        kinds = ["upcoming", "recent"] if kind == "all" else [kind]
        for k in kinds:
            path = IPO_PATHS.get(k) or IPO_PATHS["recent"]
            try:
                html = client.get_html(path, referer="https://www.screener.in/")
                items.extend(parse_ipo_table(html, list_type=k))
            except Exception as exc:
                logger.warning("IPO list fetch failed for %s: %s", k, exc)
                # upcoming path sometimes 404 — try /ipo/
                if k == "upcoming":
                    try:
                        html = client.get_html("/ipo/", referer="https://www.screener.in/")
                        items.extend(parse_ipo_table(html, list_type="upcoming"))
                    except Exception as exc2:
                        logger.warning("IPO home fetch failed: %s", exc2)
        # de-dupe by name+symbol
        seen: set[str] = set()
        unique: list[dict[str, Any]] = []
        for row in items:
            key = f"{(row.get('symbol') or '').upper()}|{(row.get('name') or '').lower()}"
            if key in seen:
                continue
            seen.add(key)
            unique.append(row)
        return {"kind": kind, "count": len(unique[:limit]), "ipos": unique[:limit]}

    def analyze(
        self,
        query: str,
        *,
        capital_inr: float | None = None,
        risk: str = "moderate",
    ) -> dict[str, Any]:
        q = (query or "").strip()
        if not q:
            raise ValueError("Provide an IPO / company name")

        risk = (risk or "moderate").lower()
        if risk not in {"conservative", "moderate", "aggressive"}:
            risk = "moderate"

        capital = float(capital_inr) if capital_inr and capital_inr > 0 else 100_000.0

        ipo_row = self._match_ipo(q)
        company_ctx = self._company_context(ipo_row.get("symbol") if ipo_row else None, q)
        news = self._ipo_news(company_ctx.get("name") or q)

        prompt = f"""You are an Indian equity IPO research assistant. Use ONLY the facts below.
Respond with ONLY valid JSON (no markdown) using this schema:
{{
  "action": "SUBSCRIBE" | "AVOID" | "WAIT",
  "confidence": 0-100,
  "one_liner": "one short sentence",
  "company_situation": "2-4 sentences on business / financials / listing context",
  "news_takeaways": ["bullet", "bullet", "bullet"],
  "bull_case": ["point"],
  "bear_case": ["point"],
  "quantity_rationale": "how much of capital to deploy and why",
  "suggested_allocation_pct": number,
  "caveats": ["not advice", "..."]
}}

Rules:
- action must be exactly SUBSCRIBE, AVOID, or WAIT
- For already-listed recent IPOs, interpret SUBSCRIBE as "add / hold listing exposure", AVOID as "do not chase", WAIT as "wait for better price/clarity"
- suggested_allocation_pct of investable capital: conservative 3-8, moderate 5-12, aggressive 8-20 (or 0 if AVOID)
- Always include a caveat that this is educational research, not SEBI-registered advice
- If data is thin, prefer WAIT and say what is missing

IPO row (Screener): {json.dumps(ipo_row or {}, ensure_ascii=False)}
Company context: {json.dumps(company_ctx, ensure_ascii=False)[:3500]}
Recent news headlines: {json.dumps(news[:12], ensure_ascii=False)[:2500]}
Investor capital (INR): {capital}
Risk profile: {risk}
"""
        raw = get_chat_llm(temperature=0.2).invoke(prompt).content
        parsed = self._parse_json(raw)
        action = str(parsed.get("action") or "WAIT").upper()
        if action not in VALID_IPO_ACTIONS:
            action = "WAIT"
        alloc = parsed.get("suggested_allocation_pct")
        try:
            alloc_f = float(alloc)
        except (TypeError, ValueError):
            alloc_f = 0.0 if action == "AVOID" else (6.0 if risk == "conservative" else 10.0 if risk == "moderate" else 15.0)
        if action == "AVOID":
            alloc_f = 0.0
        alloc_f = max(0.0, min(25.0, alloc_f))

        price = None
        if ipo_row:
            price = ipo_row.get("current_price") or ipo_row.get("ipo_price")
        if price is None:
            price = company_ctx.get("cmp")
        try:
            price_f = float(price) if price is not None else None
        except (TypeError, ValueError):
            price_f = None

        deploy = capital * (alloc_f / 100.0)
        shares = int(deploy // price_f) if price_f and price_f > 0 else 0
        # Round down to nearest 1 share; if lot unknown use shares as-is
        lots_note = None
        if shares > 0 and price_f:
            # Heuristic lot: many SME lots ~1000-3000; mainboard often 10-50. Keep shares + rupees.
            lots_note = f"~{shares} shares (~₹{shares * price_f:,.0f}) at ~₹{price_f:,.2f}"

        return {
            "query": q,
            "ipo": ipo_row,
            "company": {
                "symbol": company_ctx.get("symbol"),
                "name": company_ctx.get("name"),
                "cmp": company_ctx.get("cmp"),
            },
            "news": news[:10],
            "analysis": {
                "action": action,
                "confidence": int(parsed.get("confidence") or 50),
                "one_liner": parsed.get("one_liner") or "",
                "company_situation": parsed.get("company_situation") or "",
                "news_takeaways": parsed.get("news_takeaways") or [],
                "bull_case": parsed.get("bull_case") or [],
                "bear_case": parsed.get("bear_case") or [],
                "quantity_rationale": parsed.get("quantity_rationale") or "",
                "suggested_allocation_pct": alloc_f,
                "caveats": parsed.get("caveats")
                or [
                    "Educational research only — not investment advice.",
                    "IPOs can be volatile; size positions you can hold through drawdowns.",
                ],
            },
            "sizing": {
                "capital_inr": capital,
                "risk": risk,
                "allocation_pct": alloc_f,
                "deploy_inr": round(deploy, 2),
                "ref_price": price_f,
                "suggested_shares": shares,
                "suggestion_text": lots_note
                or ("Avoid fresh buying at current levels." if action == "AVOID" else "Price unavailable — allocate by % of capital only."),
            },
            "disclaimer": "Not SEBI-registered investment advice. Do your own diligence / consult an advisor.",
        }

    def _match_ipo(self, query: str) -> dict[str, Any] | None:
        data = self.list_ipos(kind="all", limit=120)
        q = query.lower().strip()
        q_compact = re.sub(r"[^a-z0-9]", "", q)
        best = None
        for row in data.get("ipos") or []:
            name = (row.get("name") or "").lower()
            sym = (row.get("symbol") or "").lower()
            name_compact = re.sub(r"[^a-z0-9]", "", name)
            if q == sym or q in name or name in q or (q_compact and q_compact in name_compact):
                best = row
                if q == sym or name.startswith(q):
                    return row
        return best

    def _company_context(self, symbol: str | None, query: str) -> dict[str, Any]:
        session = get_session_factory()()
        try:
            company = None
            if symbol:
                company = session.scalar(select(Company).where(Company.symbol == symbol.upper()))
            if company is None:
                # fuzzy name
                rows = session.scalars(select(Company).limit(500)).all()
                q = query.lower()
                for c in rows:
                    if c.symbol and c.symbol.lower() == q:
                        company = c
                        break
                    if c.name and q in c.name.lower():
                        company = c
                        break
            if not company:
                return {"symbol": symbol, "name": query, "note": "Not in local DB yet — analysis uses IPO list + news only."}

            ratios = session.scalars(
                select(CompanyRatio).where(CompanyRatio.company_id == company.id)
            ).all()
            metrics = session.scalars(
                select(FinancialMetric)
                .where(
                    FinancialMetric.company_id == company.id,
                    FinancialMetric.section.in_(["quarters", "profit-loss", "ratios"]),
                )
                .limit(40)
            ).all()
            news = session.scalars(
                select(NewsArticle)
                .where(NewsArticle.company_id == company.id)
                .order_by(NewsArticle.published_at.desc())
                .limit(8)
            ).all()
            return {
                "symbol": company.symbol,
                "name": company.name,
                "about": (company.about or "")[:600],
                "cmp": company.cmp,
                "pe": company.pe,
                "market_cap_cr": company.market_cap_cr,
                "ratios": {r.ratio_name: r.ratio_value for r in ratios[:20]},
                "metrics_sample": [
                    f"{m.section}|{m.metric}|{m.period}|{m.value_raw or m.value_numeric}"
                    for m in metrics[:25]
                ],
                "db_news": [{"title": n.title, "summary": n.summary} for n in news],
            }
        finally:
            session.close()

    def _ipo_news(self, name: str) -> list[dict[str, str]]:
        query = f"{name} IPO India listing"
        params = {"q": query, "hl": "en-IN", "gl": "IN", "ceid": "IN:en"}
        try:
            response = httpx.get(
                GOOGLE_NEWS_RSS, params=params, timeout=25.0, follow_redirects=True
            )
            response.raise_for_status()
        except Exception as exc:
            logger.warning("IPO news fetch failed: %s", exc)
            return []
        out: list[dict[str, str]] = []
        try:
            root = ElementTree.fromstring(response.content)
            for item in root.findall(".//item")[:15]:
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                source_el = item.find("source")
                source = source_el.text if source_el is not None else "google_news"
                if title:
                    out.append(
                        {
                            "title": sanitize_db_text(title) or title,
                            "url": link,
                            "source": sanitize_db_text(source) or "google_news",
                        }
                    )
        except Exception:
            return out
        return out

    @staticmethod
    def _parse_json(text: str) -> dict[str, Any]:
        try:
            m = _JSON_RE.search(text or "")
            if not m:
                return {}
            return json.loads(m.group(0))
        except Exception:
            return {}
