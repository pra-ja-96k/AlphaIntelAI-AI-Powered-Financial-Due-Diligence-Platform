from __future__ import annotations

import logging

from neo4j import GraphDatabase

from settings import get_settings

logger = logging.getLogger(__name__)


class Neo4jClient:
    def __init__(self) -> None:
        settings = get_settings()
        self._uri = settings.neo4j.uri
        self._user = settings.neo4j.user
        self._password = settings.neo4j.password
        self.driver = GraphDatabase.driver(
            self._uri,
            auth=(self._user, self._password),
        )
        self._ensure_constraints()

    def verify(self) -> dict:
        try:
            with self.driver.session() as session:
                result = session.run("RETURN 1 AS ok").single()
                return {
                    "connected": True,
                    "uri": self._uri,
                    "ok": result["ok"] if result else None,
                }
        except Exception as exc:
            logger.exception("Neo4j connection failed")
            return {"connected": False, "uri": self._uri, "error": str(exc)}

    def _ensure_constraints(self) -> None:
        statements = [
            "CREATE CONSTRAINT company_symbol IF NOT EXISTS FOR (c:Company) REQUIRE c.symbol IS UNIQUE",
            "CREATE INDEX news_url IF NOT EXISTS FOR (n:NewsEvent) ON (n.url)",
            "CREATE INDEX document_url IF NOT EXISTS FOR (d:Document) ON (d.url)",
        ]
        try:
            with self.driver.session() as session:
                for stmt in statements:
                    session.run(stmt)
        except Exception as exc:
            logger.warning("Neo4j constraint setup: %s", exc)

    def close(self) -> None:
        self.driver.close()

    def run_query(self, query: str, params: dict | None = None) -> list[dict]:
        with self.driver.session() as session:
            result = session.run(query, params or {})
            return [record.data() for record in result]

    def clear_company_graph(self, symbol: str) -> None:
        sym = symbol.upper()
        self.run_query(
            """
            MATCH (c:Company {symbol: $symbol})-[r:PEER_OF|COMPETES_WITH]-()
            DELETE r
            """,
            {"symbol": sym},
        )
        self.run_query(
            """
            MATCH (c:Company {symbol: $symbol})-[]->(n)
            WHERE n:Metric OR n:Financial OR n:Document OR n:NewsEvent OR n:IndustryMedian
            DETACH DELETE n
            """,
            {"symbol": sym},
        )
