from __future__ import annotations

import json
import re
from typing import TypedDict

from langgraph.graph import END, StateGraph
from sqlalchemy import select

from app.llm import get_chat_llm
from app.rag.retriever import RAGRetriever
from scraper.db.models import Company, CompanyRatio, FinancialMetric, NewsArticle
from scraper.db.session import get_session_factory

VALID_RECOMMENDATIONS = frozenset({"BUY", "SELL", "HOLD"})
_JSON_BLOCK_RE = re.compile(r"\{[\s\S]*\}")
_RECOMMENDATION_WORD_RE = re.compile(r"\b(BUY|SELL|HOLD)\b", re.IGNORECASE)


class AgentState(TypedDict):
    symbol: str
    company_name: str
    financial_summary: str
    governance_summary: str
    news_summary: str
    competitor_summary: str
    risk_summary: str
    recommendation: str
    target_view: str


def _llm():
    return get_chat_llm(temperature=0.2)


def financial_agent(state: AgentState) -> AgentState:
    session = get_session_factory()()
    try:
        company = session.scalar(select(Company).where(Company.symbol == state["symbol"]))
        if not company:
            state["financial_summary"] = "Company not found in database."
            return state
        rows = session.scalars(
            select(FinancialMetric).where(
                FinancialMetric.company_id == company.id,
                FinancialMetric.section.in_(["quarters", "profit-loss", "ratios"]),
            )
        ).all()
        ratios = session.scalars(
            select(CompanyRatio).where(CompanyRatio.company_id == company.id)
        ).all()
        data = "\n".join(
            f"{r.section}|{r.metric}|{r.period}|{r.value_raw or r.value_numeric}" for r in rows[:50]
        )
        ratio_txt = "\n".join(f"{r.ratio_name}: {r.ratio_value}" for r in ratios)
        prompt = f"""Analyze financial health for {state['company_name']} ({state['symbol']}).
Use this structured data only:
{data}
Ratios: {ratio_txt}
Summarize: revenue trend, margins, profitability, debt/leverage signals, 3 key financial risks."""
        state["financial_summary"] = _llm().invoke(prompt).content
        return state
    finally:
        session.close()


def governance_agent(state: AgentState) -> AgentState:
    session = get_session_factory()()
    try:
        company = session.scalar(select(Company).where(Company.symbol == state["symbol"]))
        if not company:
            state["governance_summary"] = "Company not found."
            return state
        shp = session.scalars(
            select(FinancialMetric).where(
                FinancialMetric.company_id == company.id,
                FinancialMetric.section == "shareholding",
            )
        ).all()
        data = "\n".join(f"{r.metric}|{r.period}|{r.value_raw}" for r in shp)
        prompt = f"""Governance analysis for {state['company_name']}:
Shareholding: {data}
About: {company.about or ''}
Comment on promoter holding, institutional presence, governance strengths/concerns."""
        state["governance_summary"] = _llm().invoke(prompt).content
        return state
    finally:
        session.close()


def news_agent(state: AgentState) -> AgentState:
    session = get_session_factory()()
    try:
        company = session.scalar(select(Company).where(Company.symbol == state["symbol"]))
        if company is None:
            state["news_summary"] = (
                "No company data available: symbol not found in the database. "
                "Cannot load news articles or document context for analysis."
            )
            return state

        retriever = RAGRetriever()
        chunks = retriever.retrieve(state["symbol"], "recent news contracts management outlook", limit=5)
        news = session.scalars(
            select(NewsArticle).where(NewsArticle.company_id == company.id).limit(20)
        ).all()
        news_txt = "\n".join(f"- {n.title}: {n.summary}" for n in news)
        doc_txt = "\n".join(c["content"][:600] for c in chunks)
        prompt = f"""News & events analysis for {state['company_name']}:
Announcements: {news_txt}
Document excerpts: {doc_txt}
Summarize material events, contracts, regulatory items, and sentiment."""
        state["news_summary"] = _llm().invoke(prompt).content
        return state
    finally:
        session.close()


def competitor_agent(state: AgentState) -> AgentState:
    session = get_session_factory()()
    try:
        company = session.scalar(select(Company).where(Company.symbol == state["symbol"]))
        if not company:
            state["competitor_summary"] = "Company not found."
            return state

        from app.services.peer_service import PeerService

        peers = PeerService(session).get_peers(company, top_k=8)
        if not peers:
            state["competitor_summary"] = (
                "No peer data available for this company yet. "
                "No unrelated fallback companies were used."
            )
            return state

        def value(number, suffix=""):
            return f"{number:,.2f}{suffix}" if number is not None else "N/A"

        peer_lines = [
            (
                f"- {p.get('name') or p['symbol']} ({p['symbol']}): "
                f"CMP INR {value(p.get('cmp'))}; "
                f"P/E {value(p.get('pe'), 'x')}; "
                f"market cap INR {value(p.get('market_cap_cr'))} crore; "
                f"quarterly sales INR {value(p.get('sales_qtr'))} crore; "
                f"quarterly sales growth {value(p.get('qtr_sales_var'), '%')}; "
                f"ROCE {value(p.get('roce'), '%')}."
            )
            for p in peers
        ]

        if company.pe is not None and company.industry_median_pe is not None:
            valuation = (
                f"{state['symbol']}'s P/E of {company.pe:.2f}x is "
                f"{'below' if company.pe < company.industry_median_pe else 'above'} "
                f"the Screener industry median of {company.industry_median_pe:.2f}x."
            )
        else:
            valuation = "A company-to-industry P/E comparison is not available."

        state["competitor_summary"] = (
            "**Peer Set & Data Source**\n"
            "The comparison below uses only Company nodes connected to the target "
            "company by Neo4j `PEER_OF` relationships. "
            "No unrelated companies are added by the language model.\n\n"
            f"**Company Metrics**\n"
            f"- {state['company_name']} ({state['symbol']}): "
            f"CMP INR {value(company.cmp)}; P/E {value(company.pe, 'x')}; "
            f"market cap INR {value(company.market_cap_cr)} crore; "
            f"dividend yield {value(company.dividend_yield, '%')}.\n\n"
            f"**Stored Peer Metrics**\n{chr(10).join(peer_lines)}\n\n"
            f"**Relative Valuation**\n{valuation} "
            f"The industry median is based on {company.industry_peer_count or 'the available'} "
            "companies in the source table. Market-cap differences indicate company size, "
            "not valuation by themselves. Metrics shown as N/A are not inferred."
        )
        return state
    finally:
        session.close()


def _parse_recommendation(text: str) -> tuple[str, str]:
    """
    Prefer structured JSON from the LLM.
    Fall back to word-boundary matching so BUYBACK does not become BUY.
    Returns (recommendation, narrative_summary).
    """
    match = _JSON_BLOCK_RE.search(text or "")
    if match:
        try:
            data = json.loads(match.group(0))
            rec = str(data.get("recommendation", "")).strip().upper()
            if rec in VALID_RECOMMENDATIONS:
                risks = data.get("risks") or []
                rationale = str(data.get("rationale") or "").strip()
                risk_lines = []
                for item in risks[:5]:
                    if isinstance(item, dict):
                        risk_lines.append(
                            f"- [{item.get('severity', 'N/A')}] {item.get('risk', item)}"
                        )
                    else:
                        risk_lines.append(f"- {item}")
                narrative = "Top risks:\n" + ("\n".join(risk_lines) if risk_lines else "(none listed)")
                if rationale:
                    narrative += f"\n\nRationale: {rationale}"
                return rec, narrative
        except (json.JSONDecodeError, TypeError, ValueError):
            pass

    # Fallback: strip buyback phrases, then whole-word match only.
    cleaned = re.sub(r"\bbuy[\s\-]?backs?\b", " ", text or "", flags=re.IGNORECASE)
    words = [w.upper() for w in _RECOMMENDATION_WORD_RE.findall(cleaned)]
    if "SELL" in words:
        return "SELL", text
    if "BUY" in words:
        return "BUY", text
    if "HOLD" in words:
        return "HOLD", text
    return "HOLD", text or "No structured recommendation returned."


def risk_agent(state: AgentState) -> AgentState:
    prompt = f"""Risk synthesis for {state['company_name']} ({state['symbol']}):

Financial: {state['financial_summary'][:1500]}
Governance: {state['governance_summary'][:800]}
News: {state['news_summary'][:800]}
Competition: {state['competitor_summary'][:800]}

Respond with ONLY valid JSON (no markdown, no extra text) using this schema:
{{
  "recommendation": "BUY" | "SELL" | "HOLD",
  "risks": [
    {{"risk": "short risk description", "severity": "High" | "Medium" | "Low"}}
  ],
  "rationale": "brief investment rationale"
}}

Rules:
- recommendation MUST be exactly one of: BUY, SELL, HOLD
- Include up to 5 risks
- Do not use words like BUYBACK inside the recommendation field"""
    response = _llm().invoke(prompt).content
    recommendation, narrative = _parse_recommendation(response)
    state["risk_summary"] = narrative
    state["recommendation"] = recommendation
    state["target_view"] = narrative[-500:]
    return state


def build_agent_graph():
    graph = StateGraph(AgentState)
    graph.add_node("financial", financial_agent)
    graph.add_node("governance", governance_agent)
    graph.add_node("news", news_agent)
    graph.add_node("competitor", competitor_agent)
    graph.add_node("risk", risk_agent)
    graph.set_entry_point("financial")
    graph.add_edge("financial", "governance")
    graph.add_edge("governance", "news")
    graph.add_edge("news", "competitor")
    graph.add_edge("competitor", "risk")
    graph.add_edge("risk", END)
    return graph.compile()


class MultiAgentAnalyzer:
    def run(self, symbol: str) -> AgentState:
        symbol = symbol.upper()
        session = get_session_factory()()
        try:
            company = session.scalar(select(Company).where(Company.symbol == symbol))
            if not company:
                raise ValueError(f"Company {symbol} not found")
            initial: AgentState = {
                "symbol": symbol,
                "company_name": company.name or symbol,
                "financial_summary": "",
                "governance_summary": "",
                "news_summary": "",
                "competitor_summary": "",
                "risk_summary": "",
                "recommendation": "",
                "target_view": "",
            }
            return build_agent_graph().invoke(initial)
        finally:
            session.close()
