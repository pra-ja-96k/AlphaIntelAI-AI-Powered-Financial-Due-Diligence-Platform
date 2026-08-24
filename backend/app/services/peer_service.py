from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.graph.neo4j_client import Neo4jClient
from scraper.db.models import Company, CompanyPeer
from scraper.db.session import get_session_factory

logger = logging.getLogger(__name__)


class PeerService:
    """
    Peer access for reports/API and graph ingestion.

    Reports and API comparisons read only Neo4j PEER_OF relationships.
    The SQL company_peers table is used only as the source for building those edges.
    """

    def __init__(self, session: Session | None = None) -> None:
        self._external_session = session
        self.session_factory = get_session_factory()

    def get_peers(self, company: Company | str, top_k: int = 8) -> list[dict]:
        """Return only peers connected to the company by Neo4j PEER_OF edges."""
        symbol = company.upper() if isinstance(company, str) else company.symbol.upper()
        neo4j = Neo4jClient()
        try:
            return neo4j.run_query(
                """
                MATCH (c:Company {symbol: $symbol})-[r:PEER_OF]-(p:Company)
                RETURN
                    p.symbol AS symbol,
                    p.name AS name,
                    r.rank AS rank,
                    coalesce(r.cmp, p.cmp) AS cmp,
                    coalesce(r.pe, p.pe) AS pe,
                    coalesce(r.market_cap_cr, p.market_cap_cr) AS market_cap_cr,
                    coalesce(r.dividend_yield, p.dividend_yield) AS dividend_yield,
                    r.np_qtr AS np_qtr,
                    r.qtr_profit_var AS qtr_profit_var,
                    r.sales_qtr AS sales_qtr,
                    r.qtr_sales_var AS qtr_sales_var,
                    r.roce AS roce,
                    coalesce(r.source, 'moneycontrol') AS source,
                    false AS is_subject
                ORDER BY r.rank ASC, p.symbol ASC
                LIMIT $limit
                """,
                {"symbol": symbol, "limit": top_k},
            )
        finally:
            neo4j.close()

    def get_stored_peers(self, company: Company | str, top_k: int = 8) -> list[dict]:
        """Read scraped SQL peers for graph construction only."""
        owns_session = self._external_session is None
        session = self._external_session or self.session_factory()
        try:
            if isinstance(company, str):
                company_obj = session.scalar(
                    select(Company).where(Company.symbol == company.upper())
                )
            else:
                company_obj = company

            if not company_obj:
                return []

            rows = session.scalars(
                select(CompanyPeer)
                .where(
                    CompanyPeer.company_id == company_obj.id,
                    CompanyPeer.peer_symbol != company_obj.symbol,
                )
                .order_by(CompanyPeer.rank.asc().nullslast(), CompanyPeer.id.asc())
                .limit(top_k)
            ).all()

            return [self._row_dict(r) for r in rows]
        finally:
            if owns_session:
                session.close()

    def get_comparison(self, symbol: str, top_k: int = 8) -> dict:
        """API-shaped peer comparison including industry median from screener."""
        symbol = symbol.upper()
        session = self.session_factory()
        try:
            company = session.scalar(select(Company).where(Company.symbol == symbol))
            if not company:
                raise ValueError(f"Company {symbol} not found")

            # Ensure peers are sector-correct and size-comparable before serving UI.
            if self._needs_peer_refresh(company):
                try:
                    from app.graph.builder import GraphBuilder
                    from scraper.services.company_scraper import CompanyScraperService

                    logger.info("Refreshing peers for %s (stale/poor quality set)", symbol)
                    CompanyScraperService().refresh_peers(symbol)
                    GraphBuilder().build_for_company(symbol)
                    session.expire_all()
                    company = session.scalar(select(Company).where(Company.symbol == symbol))
                except Exception:
                    logger.exception("Peer refresh failed for %s", symbol)

            peers = self.get_peers(company, top_k=top_k)
            peer_source = None
            for p in peers:
                if p.get("source"):
                    peer_source = p["source"]
                    break
            if peer_source is None:
                stored = self.get_stored_peers(company, top_k=1)
                peer_source = (stored[0].get("source") if stored else None) or "moneycontrol"

            subject = {
                "symbol": company.symbol,
                "name": company.name,
                "rank": 0,
                "cmp": company.cmp,
                "pe": company.pe,
                "market_cap_cr": company.market_cap_cr,
                "dividend_yield": company.dividend_yield,
                "np_qtr": None,
                "qtr_profit_var": None,
                "sales_qtr": None,
                "qtr_sales_var": None,
                "roce": None,
                "is_subject": True,
                "source": peer_source,
            }
            return {
                "symbol": symbol,
                "company_name": company.name,
                "peers": [subject] + peers,
                "peer_source": peer_source,
                "message": (
                    None
                    if peers
                    else "No peer data available for this company yet."
                ),
                "industry_averages": {
                    "pe": company.industry_median_pe,
                    "cmp": company.industry_median_cmp,
                    "market_cap_cr": company.industry_median_mcap_cr,
                    "peer_count": company.industry_peer_count,
                    "source": "screener_median",
                },
                "source": "neo4j_peer_of",
            }
        finally:
            session.close()

    def _needs_peer_refresh(self, company: Company) -> bool:
        """Refresh when peers are missing or not yet on Moneycontrol sector peers."""
        stored = self.get_stored_peers(company, top_k=8)
        if len(stored) < 2:
            return True
        sources = {(p.get("source") or "").lower() for p in stored}
        if "moneycontrol" in sources:
            # Still refresh if stored peers are absurdly far from subject size.
            subject_mcap = company.market_cap_cr
            if not subject_mcap or subject_mcap <= 0:
                return False
            ratios = [
                float(p["market_cap_cr"]) / float(subject_mcap)
                for p in stored
                if p.get("market_cap_cr")
            ]
            if ratios and not any(0.15 <= r <= 8.0 for r in ratios):
                return True
            return False
        return True

    @staticmethod
    def _row_dict(row: CompanyPeer) -> dict:
        return {
            "symbol": row.peer_symbol,
            "name": row.peer_name,
            "rank": row.rank,
            "cmp": row.cmp,
            "pe": row.pe,
            "market_cap_cr": row.market_cap_cr,
            "dividend_yield": row.dividend_yield,
            "np_qtr": row.np_qtr,
            "qtr_profit_var": row.qtr_profit_var,
            "sales_qtr": row.sales_qtr,
            "qtr_sales_var": row.qtr_sales_var,
            "roce": row.roce,
            "source": getattr(row, "source", None) or "moneycontrol",
            "is_subject": False,
        }
