from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import select

from app.llm import get_chat_llm
from app.rag.retriever import RAGRetriever
from scraper.db.models import Company, FinancialMetric, NewsArticle, YearlyFinancial
from scraper.db.session import get_session_factory


class RAGService:
    def __init__(self) -> None:
        self.retriever = RAGRetriever()
        self.llm = get_chat_llm(temperature=0.2)
        self.session_factory = get_session_factory()

    def answer(self, symbol: str, question: str) -> dict:
        symbol = symbol.upper()
        chunks = self.retriever.retrieve(symbol, question)
        financial_context = self._financial_context(symbol)
        news_context, news_sources = self._news_context(symbol)

        doc_context = "\n\n".join(
            f"[{self._document_citation(c)}]\n{c['content'][:1200]}"
            for c in chunks[:6]
        )
        document_sources = list(
            dict.fromkeys(self._document_citation(chunk) for chunk in chunks)
        )

        prompt = f"""You are a financial due diligence analyst for AlphaIntelAI. Answer using ONLY the provided data sources.
If the answer is not in the data, say what is missing. Cite sources using the
exact bracketed citation labels shown in the supplied context, including their
date or fiscal period.

When sources disagree, prefer the MOST RECENT fiscal period / document date.
If the user asks about a specific month/quarter (e.g. July 2026 / Q1 FY27),
only use excerpts from that period; do not substitute older quarters silently.
Correct obvious typos in the question (e.g. plolymer → polymer) when matching facts.

IMPORTANT: "PAT" means Profit After Tax. In the data it may appear as:
- Yearly PAT (Cr) rows
- Net Profit / Net Profit+ in quarters or profit-loss tables
Use those rows directly — do not say PAT is missing if Net Profit or Yearly PAT is present.

If the user greets you or sends a casual message (hi, hello, thanks, etc.), reply briefly and warmly in 1–2 sentences. Do NOT dump financial analysis unless they asked for it.

Company: {symbol}

=== Document excerpts (annual reports, concalls, filings) ===
{doc_context or 'No document chunks indexed yet.'}

=== Structured financials (PostgreSQL) ===
{financial_context}

=== News & announcements ===
{news_context}

Question: {question}

Provide a clear, cited answer (or a short greeting reply if that is all they asked for):"""

        response = self.llm.invoke(prompt)
        return {
            "answer": response.content,
            "sources": {
                "documents": document_sources,
                "news": news_sources,
                "financial_metrics_used": bool(financial_context.strip()),
                "news_items_used": bool(news_context.strip()),
            },
        }

    def _financial_context(self, symbol: str) -> str:
        session = self.session_factory()
        try:
            company = session.scalar(select(Company).where(Company.symbol == symbol))
            if not company:
                return ""
            lines: list[str] = [
                f"Company: {company.name} ({company.symbol})",
                f"CMP: {company.cmp} | PE: {company.pe} | Market Cap Cr: {company.market_cap_cr}",
            ]

            yearly = session.scalars(
                select(YearlyFinancial)
                .where(YearlyFinancial.company_id == company.id)
                .order_by(YearlyFinancial.year.desc())
                .limit(12)
            ).all()
            if yearly:
                lines.append("Yearly Sales & PAT (Profit After Tax), Rs Cr:")
                for y in yearly:
                    lines.append(
                        f"yearly | Year {y.year} ({y.period}) | Sales={y.sales} | PAT={y.pat}"
                    )

            rows = session.scalars(
                select(FinancialMetric)
                .where(
                    FinancialMetric.company_id == company.id,
                    FinancialMetric.section.in_(["quarters", "profit-loss"]),
                )
                .limit(80)
            ).all()
            # Prefer profit / sales rows for PAT comparisons
            preferred = []
            other = []
            for row in rows:
                key = (row.metric or "").lower()
                if any(
                    tok in key
                    for tok in ("net profit", "pat", "sales", "revenue", "profit before")
                ):
                    preferred.append(row)
                else:
                    other.append(row)
            ordered = (preferred + other)[:36]
            if ordered:
                lines.append("Quarterly / P&L metrics:")
            for row in ordered:
                val = row.value_raw or row.value_numeric
                metric = row.metric or ""
                # Make PAT alias explicit for the LLM
                if "net profit" in metric.lower() and "pat" not in metric.lower():
                    metric = f"{metric} (PAT)"
                lines.append(f"{row.section} | {metric} | {row.period} | {val}")
            return "\n".join(lines)
        finally:
            session.close()

    def _news_context(self, symbol: str) -> tuple[str, list[str]]:
        session = self.session_factory()
        try:
            company = session.scalar(select(Company).where(Company.symbol == symbol))
            if not company:
                return "", []
            articles = session.scalars(
                select(NewsArticle)
                .where(NewsArticle.company_id == company.id)
                .order_by(NewsArticle.created_at.desc())
                .limit(15)
            ).all()
            labels = [self._news_citation(article) for article in articles]
            context = "\n".join(
                f"- [{label}] {article.summary or ''} ({article.source})"
                for article, label in zip(articles, labels)
            )
            return context, labels
        finally:
            session.close()

    @classmethod
    def _document_citation(cls, chunk: dict) -> str:
        """Build a readable citation from PostgreSQL/Qdrant document metadata."""
        doc_type = (chunk.get("doc_type") or "document").lower()
        title = (chunk.get("source_title") or "").strip()
        names = {
            "annual_report": "Annual Report",
            "concall": (
                "Con-call presentation"
                if title.upper() == "PPT"
                else "Con-call transcript"
                if "transcript" in title.lower()
                else "Con-call"
            ),
            "credit_rating": "Credit Rating",
            "announcement": (
                "Investor Presentation"
                if "investor presentation" in title.lower()
                else "Analyst / Investor Meet"
                if "analyst" in title.lower() or "investor meet" in title.lower()
                else "Announcement"
            ),
        }
        base = names.get(doc_type, doc_type.replace("_", " ").title())

        financial_year = str(chunk.get("financial_year") or "").strip()
        fiscal_period = str(chunk.get("fiscal_period") or "").strip()
        readable_date = cls._readable_date(chunk.get("document_date"))
        if doc_type == "annual_report" and financial_year:
            return f"{base} FY{financial_year[-2:]}"

        details = [item for item in (fiscal_period, readable_date) if item]
        if details:
            return f"{base} ({', '.join(details)})"
        if title and title.lower() not in {
            "transcript",
            "ppt",
            "rating update",
        }:
            return f"{base}: {title}"
        return base

    @classmethod
    def _news_citation(cls, article: NewsArticle) -> str:
        category = (article.category or "news").replace("_", " ").title()
        readable_date = cls._readable_date(article.published_at)
        date_suffix = f" ({readable_date})" if readable_date else ""
        return f"{category}{date_suffix}: {article.title}"

    @staticmethod
    def _readable_date(value: str | date | datetime | None) -> str | None:
        if not value:
            return None
        parsed: date
        if isinstance(value, datetime):
            parsed = value.date()
        elif isinstance(value, date):
            parsed = value
        else:
            try:
                parsed = datetime.fromisoformat(value).date()
            except ValueError:
                return str(value)
        if parsed.day == 1:
            return parsed.strftime("%B %Y")
        return f"{parsed.strftime('%B')} {parsed.day}, {parsed.year}"
