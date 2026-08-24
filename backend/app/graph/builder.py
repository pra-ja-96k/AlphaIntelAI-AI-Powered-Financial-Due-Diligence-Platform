from __future__ import annotations

from sqlalchemy import select

from app.graph.neo4j_client import Neo4jClient
from app.services.peer_service import PeerService
from scraper.db.models import Company, CompanyDocument, CompanyRatio, FinancialMetric, NewsArticle
from scraper.db.session import get_session_factory
from scraper.parsers.utils import sanitize_db_text


def _neo_str(value: str | None, *, max_len: int | None = None) -> str:
    return sanitize_db_text(value, max_len=max_len) or ""


class GraphBuilder:
    def __init__(self) -> None:
        self.neo4j = Neo4jClient()
        self.session_factory = get_session_factory()
        self.peers = PeerService()

    def build_for_company(self, symbol: str) -> dict[str, int]:
        symbol = symbol.upper()
        session = self.session_factory()
        try:
            company = session.scalar(select(Company).where(Company.symbol == symbol))
            if not company:
                raise ValueError(f"Company {symbol} not found")

            self.neo4j.clear_company_graph(symbol)

            # 1) Company node (single upsert) + industry median fields
            self.neo4j.run_query(
                """
                MERGE (c:Company {symbol: $symbol})
                SET c.name = $name, c.about = $about, c.market_cap_cr = $mcap,
                    c.pe = $pe, c.cmp = $cmp,
                    c.industry_median_pe = $industry_median_pe,
                    c.industry_median_cmp = $industry_median_cmp,
                    c.industry_median_mcap_cr = $industry_median_mcap,
                    c.industry_peer_count = $industry_peer_count
                """,
                {
                    "symbol": symbol,
                    "name": _neo_str(company.name),
                    "about": _neo_str(company.about, max_len=500),
                    "mcap": company.market_cap_cr,
                    "pe": company.pe,
                    "cmp": company.cmp,
                    "industry_median_pe": company.industry_median_pe,
                    "industry_median_cmp": company.industry_median_cmp,
                    "industry_median_mcap": company.industry_median_mcap_cr,
                    "industry_peer_count": company.industry_peer_count,
                },
            )

            if company.industry_median_pe is not None or company.industry_peer_count:
                self.neo4j.run_query(
                    """
                    MATCH (c:Company {symbol: $symbol})
                    MERGE (m:IndustryMedian {symbol: $symbol})
                    SET m.pe = $pe, m.cmp = $cmp, m.market_cap_cr = $mcap,
                        m.peer_count = $peer_count, m.source = 'screener'
                    MERGE (c)-[:HAS_INDUSTRY_MEDIAN]->(m)
                    """,
                    {
                        "symbol": symbol,
                        "pe": company.industry_median_pe,
                        "cmp": company.industry_median_cmp,
                        "mcap": company.industry_median_mcap_cr,
                        "peer_count": company.industry_peer_count,
                    },
                )

            # 2) Metrics — one UNWIND batch
            ratios = session.scalars(
                select(CompanyRatio).where(CompanyRatio.company_id == company.id)
            ).all()
            if ratios:
                self.neo4j.run_query(
                    """
                    MATCH (c:Company {symbol: $symbol})
                    UNWIND $rows AS row
                    MERGE (m:Metric {name: row.name, symbol: $symbol})
                    SET m.value = row.value
                    MERGE (c)-[:HAS_METRIC]->(m)
                    """,
                    {
                        "symbol": symbol,
                        "rows": [
                            {
                                "name": _neo_str(r.ratio_name),
                                "value": _neo_str(r.ratio_value),
                            }
                            for r in ratios
                        ],
                    },
                )

            # 3) Documents — one UNWIND batch
            docs = session.scalars(
                select(CompanyDocument).where(
                    CompanyDocument.company_id == company.id,
                    CompanyDocument.doc_type.in_(("annual_report", "concall")),
                )
            ).all()
            if docs:
                self.neo4j.run_query(
                    """
                    MATCH (c:Company {symbol: $symbol})
                    UNWIND $rows AS row
                    MERGE (d:Document {url: row.url})
                    SET d.title = row.title, d.doc_type = row.doc_type
                    MERGE (c)-[:HAS_DOCUMENT]->(d)
                    """,
                    {
                        "symbol": symbol,
                        "rows": [
                            {
                                "url": _neo_str(d.url),
                                "title": _neo_str(d.title, max_len=200),
                                "doc_type": _neo_str(d.doc_type),
                            }
                            for d in docs
                        ],
                    },
                )

            # 4) News — one UNWIND batch
            news_items = session.scalars(
                select(NewsArticle).where(NewsArticle.company_id == company.id).limit(30)
            ).all()
            if news_items:
                self.neo4j.run_query(
                    """
                    MATCH (c:Company {symbol: $symbol})
                    UNWIND $rows AS row
                    MERGE (n:NewsEvent {url: row.url})
                    SET n.title = row.title, n.category = row.category, n.source = row.source
                    MERGE (c)-[:MENTIONED_IN]->(n)
                    """,
                    {
                        "symbol": symbol,
                        "rows": [
                            {
                                "url": _neo_str(item.url),
                                "title": _neo_str(item.title, max_len=200),
                                "category": _neo_str(item.category),
                                "source": _neo_str(item.source),
                            }
                            for item in news_items
                        ],
                    },
                )

            # 5) Scraped peers become the graph's canonical PEER_OF relationships.
            peers = self.peers.get_stored_peers(company, top_k=8)
            if peers:
                self.neo4j.run_query(
                    """
                    MATCH (c:Company {symbol: $symbol})
                    UNWIND $rows AS row
                    MERGE (p:Company {symbol: row.peer_symbol})
                    SET p.name = row.peer_name,
                        p.cmp = row.cmp,
                        p.pe = row.pe,
                        p.market_cap_cr = row.market_cap_cr,
                        p.dividend_yield = row.dividend_yield,
                        p.np_qtr = row.np_qtr,
                        p.qtr_profit_var = row.qtr_profit_var,
                        p.sales_qtr = row.sales_qtr,
                        p.qtr_sales_var = row.qtr_sales_var,
                        p.roce = row.roce
                    MERGE (c)-[r:PEER_OF]->(p)
                    SET r.rank = row.rank,
                        r.cmp = row.cmp,
                        r.pe = row.pe,
                        r.market_cap_cr = row.market_cap_cr,
                        r.dividend_yield = row.dividend_yield,
                        r.np_qtr = row.np_qtr,
                        r.qtr_profit_var = row.qtr_profit_var,
                        r.sales_qtr = row.sales_qtr,
                        r.qtr_sales_var = row.qtr_sales_var,
                        r.roce = row.roce,
                        r.source = coalesce(row.source, 'moneycontrol')
                    """,
                    {
                        "symbol": symbol,
                        "rows": [
                            {
                                "peer_symbol": p["symbol"],
                                "peer_name": _neo_str(p.get("name")),
                                "rank": p.get("rank"),
                                "cmp": p.get("cmp"),
                                "pe": p.get("pe"),
                                "market_cap_cr": p.get("market_cap_cr"),
                                "dividend_yield": p.get("dividend_yield"),
                                "np_qtr": p.get("np_qtr"),
                                "qtr_profit_var": p.get("qtr_profit_var"),
                                "sales_qtr": p.get("sales_qtr"),
                                "qtr_sales_var": p.get("qtr_sales_var"),
                                "roce": p.get("roce"),
                                "source": p.get("source") or "moneycontrol",
                            }
                            for p in peers
                        ],
                    },
                )

            # 6) Financials — one UNWIND batch
            key_metrics = session.scalars(
                select(FinancialMetric)
                .where(
                    FinancialMetric.company_id == company.id,
                    FinancialMetric.metric.in_(["Sales+", "Net Profit+", "OPM %", "ROE %"]),
                )
                .limit(20)
            ).all()
            if key_metrics:
                self.neo4j.run_query(
                    """
                    MATCH (c:Company {symbol: $symbol})
                    UNWIND $rows AS row
                    MERGE (f:Financial {metric: row.metric, period: row.period, symbol: $symbol})
                    SET f.value = row.value
                    MERGE (c)-[:REPORTED]->(f)
                    """,
                    {
                        "symbol": symbol,
                        "rows": [
                            {
                                "metric": m.metric,
                                "period": m.period,
                                "value": m.value_raw or str(m.value_numeric),
                            }
                            for m in key_metrics
                        ],
                    },
                )

            return {
                "ratios": len(ratios),
                "documents": len(docs),
                "news": len(news_items),
                "peers": len(peers),
            }
        finally:
            session.close()

    def get_graph_for_ui(self, symbol: str) -> dict:
        symbol = symbol.upper()
        nodes_map: dict[str, dict] = {}
        edges: list[dict] = []

        def add_node(node_id: str, label: str, ntype: str) -> None:
            if node_id not in nodes_map:
                nodes_map[node_id] = {"id": node_id, "label": label, "type": ntype}

        records = self.neo4j.run_query(
            """
            MATCH (c:Company {symbol: $symbol})-[r]->(n)
            RETURN type(r) AS rel, labels(n)[0] AS ntype,
                   CASE labels(n)[0]
                     WHEN 'Document' THEN 'doc:' + n.url
                     WHEN 'NewsEvent' THEN 'news:' + n.url
                     WHEN 'Metric' THEN 'metric:' + n.name
                     WHEN 'Financial' THEN 'fin:' + n.metric + ':' + n.period
                     WHEN 'Company' THEN 'peer:' + n.symbol
                     WHEN 'IndustryMedian' THEN 'industry:' + n.symbol
                     ELSE elementId(n)
                   END AS nid,
                   coalesce(n.name, n.title, n.metric, n.symbol, 'Industry Median') AS label
            LIMIT 200
            """,
            {"symbol": symbol},
        )
        add_node(symbol, symbol, "Company")
        for rec in records:
            target_id = f"{rec['ntype']}:{rec['nid']}"
            add_node(target_id, str(rec["label"])[:40], rec["ntype"])
            edges.append({"source": symbol, "target": target_id, "label": rec["rel"]})

        return {"nodes": list(nodes_map.values()), "edges": edges}
