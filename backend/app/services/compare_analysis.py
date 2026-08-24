"""Multi-company comparison: RAG chat + headwinds/tailwinds + verdict."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from sqlalchemy import select

from app.llm import get_chat_llm
from app.rag.retriever import RAGRetriever
from app.rag.service import RAGService
from scraper.db.models import Company, FinancialMetric, NewsArticle
from scraper.db.session import get_session_factory

logger = logging.getLogger(__name__)

MAX_COMPARE_SYMBOLS = 5


class CompareService:
    def __init__(self) -> None:
        self.rag = RAGService()
        self.retriever = RAGRetriever()
        self.llm = get_chat_llm(temperature=0.2)
        self.session_factory = get_session_factory()

    def answer_multi(self, symbols: list[str], question: str) -> dict[str, Any]:
        symbols = self._normalize_symbols(symbols)
        if len(symbols) < 1:
            raise ValueError("At least one company symbol is required")
        if len(symbols) == 1:
            single = self.rag.answer(symbols[0], question)
            return {
                "symbols": symbols,
                "question": question,
                "answer": single["answer"],
                "sources": single.get("sources") or {},
                "mode": "single",
            }

        sections: list[str] = []
        all_doc_sources: list[str] = []
        all_news_sources: list[str] = []
        for symbol in symbols:
            chunks = self.retriever.retrieve(symbol, question)
            financial_context = self.rag._financial_context(symbol)
            news_context, news_sources = self.rag._news_context(symbol)
            doc_context = "\n\n".join(
                f"[{self.rag._document_citation(c)}]\n{c['content'][:900]}"
                for c in chunks[:4]
            )
            doc_sources = [
                f"{symbol}: {self.rag._document_citation(c)}" for c in chunks[:4]
            ]
            all_doc_sources.extend(doc_sources)
            all_news_sources.extend([f"{symbol}: {s}" for s in news_sources[:8]])
            sections.append(
                f"===== COMPANY {symbol} =====\n"
                f"=== Documents ===\n{doc_context or 'No document chunks.'}\n\n"
                f"=== Financials ===\n{financial_context or 'No financials.'}\n\n"
                f"=== News ===\n{news_context or 'No news.'}\n"
            )

        prompt = f"""You are a financial due diligence analyst comparing multiple Indian listed companies.
Answer using ONLY the provided data for EACH company. You MUST cover every ticker in: {', '.join(symbols)}.
ALWAYS format numeric comparisons as GitHub-flavored markdown tables (with | headers | and |---|) so the UI can render them.
Use **bold** sparingly for tickers and key numbers. Use short headings (###).
For PAT questions: use "Yearly ... PAT=" rows and any "Net Profit (PAT)" rows — PAT = Profit After Tax.
Never answer for only one company when multiple are listed.
If data is missing for a company, say so explicitly for that ticker only. Cite bracketed labels.

IMPORTANT: Answer the user's actual question. If they greet you, say thanks, or ask something unrelated to a financial comparison, reply briefly and politely in 1–3 sentences — do NOT invent a full comparative analysis unless they asked to compare metrics/companies.

Companies: {', '.join(symbols)}

{chr(10).join(sections)}

Question: {question}

Provide a clear answer (if comparing: markdown tables + brief conclusion covering ALL companies):"""

        response = self.llm.invoke(prompt)
        return {
            "symbols": symbols,
            "question": question,
            "answer": response.content,
            "sources": {
                "documents": list(dict.fromkeys(all_doc_sources))[:40],
                "news": list(dict.fromkeys(all_news_sources))[:40],
            },
            "mode": "multi",
        }

    def headwinds_tailwinds(self, symbols: list[str]) -> dict[str, Any]:
        symbols = self._normalize_symbols(symbols)
        if len(symbols) < 2:
            raise ValueError("Select at least 2 companies for headwind/tailwind comparison")

        snapshots = {sym: self._company_snapshot(sym) for sym in symbols}
        snapshot_block = "\n\n".join(
            f"===== {sym} =====\n{snapshots[sym]}" for sym in symbols
        )

        prompt = f"""You are a equity research analyst. Using ONLY the data below, produce a JSON object
(no markdown fences) with this exact schema:

{{
  "companies": [
    {{
      "symbol": "TICKER",
      "name": "Company Name",
      "tailwinds": ["...", "...", "..."],
      "headwinds": ["...", "...", "..."],
      "score": 0
    }}
  ],
  "conclusion": {{
    "winner": "TICKER",
    "summary": "2-4 sentences on which company is relatively better and why",
    "rationale": [
      "point considering valuation",
      "point considering growth/profitability",
      "point considering risks/headwinds",
      "point considering overall risk-reward"
    ],
    "scenarios": {{
      "bull": "who benefits most if sector/growth improves and why",
      "base": "who is preferable in a normal environment and why",
      "bear": "who is more resilient if conditions worsen and why"
    }},
    "caveats": ["important caveats or missing data"]
  }}
}}

Rules:
- score is 0-100 relative attractiveness vs the peer set (not absolute).
- Each company must have 3-5 headwinds and 3-5 tailwinds, concrete and data-grounded.
- winner must be one of: {', '.join(symbols)}
- Prefer balance: growth, margins, returns, leverage signals, valuation (PE/mcap), news tone.
- If data is thin, still answer but list caveats.

Data:
{snapshot_block}
"""
        response = self.llm.invoke(prompt)
        raw = (response.content or "").strip()
        parsed = self._parse_json(raw)
        # Ensure all requested symbols appear
        by_sym = {
            (c.get("symbol") or "").upper(): c
            for c in (parsed.get("companies") or [])
            if isinstance(c, dict)
        }
        companies_out = []
        for sym in symbols:
            row = by_sym.get(sym) or {
                "symbol": sym,
                "name": sym,
                "tailwinds": [],
                "headwinds": [],
                "score": None,
            }
            row["symbol"] = sym
            companies_out.append(row)

        conclusion = parsed.get("conclusion") or {}
        return {
            "symbols": symbols,
            "companies": companies_out,
            "conclusion": conclusion,
            "raw_model_text": raw if not parsed.get("companies") else None,
        }

    def _company_snapshot(self, symbol: str) -> str:
        session = self.session_factory()
        try:
            company = session.scalar(select(Company).where(Company.symbol == symbol))
            if not company:
                return f"No company record for {symbol}."
            lines = [
                f"Name: {company.name}",
                f"CMP: {company.cmp}",
                f"PE: {company.pe}",
                f"Market Cap (Cr): {company.market_cap_cr}",
                f"Dividend Yield: {company.dividend_yield}",
                f"About: {(company.about or '')[:500]}",
            ]
            metrics = session.scalars(
                select(FinancialMetric)
                .where(
                    FinancialMetric.company_id == company.id,
                    FinancialMetric.section.in_(["quarters", "profit-loss", "ratios"]),
                )
                .limit(50)
            ).all()
            lines.append("Key financials:")
            for m in metrics[:30]:
                lines.append(
                    f"- {m.section} | {m.metric} | {m.period} | {m.value_raw or m.value_numeric}"
                )
            news = session.scalars(
                select(NewsArticle)
                .where(NewsArticle.company_id == company.id)
                .order_by(NewsArticle.created_at.desc())
                .limit(10)
            ).all()
            if news:
                lines.append("Recent news:")
                for n in news:
                    lines.append(
                        f"- [{n.sentiment or 'n/a'}] {n.title} — {(n.summary or '')[:180]}"
                    )
            # Light RAG context for qualitative colour
            chunks = self.retriever.retrieve(
                symbol, "business risks growth outlook competition margins debt"
            )
            if chunks:
                lines.append("Document excerpts:")
                for c in chunks[:3]:
                    lines.append(f"- {c['content'][:400]}")
            return "\n".join(lines)
        finally:
            session.close()

    @staticmethod
    def _normalize_symbols(symbols: list[str]) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for s in symbols or []:
            sym = (s or "").split("—")[0].strip().upper()
            if not sym or sym in seen:
                continue
            seen.add(sym)
            out.append(sym)
            if len(out) >= MAX_COMPARE_SYMBOLS:
                break
        return out

    @staticmethod
    def _parse_json(text: str) -> dict[str, Any]:
        text = text.strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\s*", "", text)
            text = re.sub(r"\s*```$", "", text)
        try:
            data = json.loads(text)
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            m = re.search(r"\{.*\}", text, flags=re.S)
            if not m:
                return {}
            try:
                data = json.loads(m.group(0))
                return data if isinstance(data, dict) else {}
            except json.JSONDecodeError:
                logger.warning("Failed to parse compare JSON from model")
                return {}
