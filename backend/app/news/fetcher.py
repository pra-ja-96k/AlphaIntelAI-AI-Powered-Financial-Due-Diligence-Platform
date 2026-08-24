from __future__ import annotations

import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree

import httpx
from sqlalchemy.orm import Session

from scraper.db.models import Company, CompanyDocument, NewsArticle
from scraper.parsers.utils import sanitize_db_text

GOOGLE_NEWS_RSS = "https://news.google.com/rss/search"


def fetch_and_store_news(session: Session, company: Company) -> int:
    """Fetch Google News RSS + promote screener announcements into news_articles."""
    promoted = _promote_documents(session, company)
    fetched = _fetch_google_news(session, company)
    session.flush()
    return promoted + fetched


def _promote_documents(session: Session, company: Company) -> int:
    docs = (
        session.query(CompanyDocument)
        .filter(CompanyDocument.company_id == company.id)
        .all()
    )
    count = 0
    for doc in docs:
        if doc.doc_type not in {"announcement", "credit_rating", "concall"}:
            continue
        existing = (
            session.query(NewsArticle)
            .filter_by(company_id=company.id, url=doc.url)
            .first()
        )
        published_at = (
            datetime.combine(
                doc.document_date,
                datetime.min.time(),
                tzinfo=timezone.utc,
            )
            if doc.document_date
            else datetime.now(timezone.utc)
        )
        if existing:
            if doc.document_date:
                existing.published_at = published_at
            continue
        session.add(
            NewsArticle(
                company_id=company.id,
                title=sanitize_db_text(doc.title) or "Untitled",
                summary=sanitize_db_text(doc.meta),
                url=sanitize_db_text(doc.url) or "",
                source=sanitize_db_text(doc.source or "bse") or "bse",
                category=doc.doc_type,
                sentiment=_estimate_sentiment(doc.title, doc.meta),
                published_at=published_at,
            )
        )
        count += 1
    return count


def _fetch_google_news(session: Session, company: Company) -> int:
    query = f"{company.name or company.symbol} stock India NSE BSE"
    params = {"q": query, "hl": "en-IN", "gl": "IN", "ceid": "IN:en"}
    try:
        response = httpx.get(GOOGLE_NEWS_RSS, params=params, timeout=30.0, follow_redirects=True)
        response.raise_for_status()
    except Exception:
        return 0

    count = 0
    try:
        root = ElementTree.fromstring(response.content)
    except ElementTree.ParseError:
        return 0

    for item in root.findall(".//item")[:25]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub = item.findtext("pubDate")
        source_el = item.find("source")
        source = source_el.text if source_el is not None else "google_news"
        summary = item.findtext("description") or ""

        if not title or not link:
            continue
        if session.query(NewsArticle).filter_by(company_id=company.id, url=link).first():
            continue

        published_at = datetime.now(timezone.utc)
        if pub:
            try:
                published_at = parsedate_to_datetime(pub).astimezone(timezone.utc)
            except Exception:
                pass

        session.add(
            NewsArticle(
                company_id=company.id,
                title=sanitize_db_text(_clean_html(title)) or "Untitled",
                summary=sanitize_db_text(_clean_html(summary), max_len=500),
                url=sanitize_db_text(link) or "",
                source=sanitize_db_text(source) or "google_news",
                category="market_news",
                sentiment=_estimate_sentiment(title, summary),
                published_at=published_at,
            )
        )
        count += 1
    return count


def _estimate_sentiment(title: str, summary: str | None) -> str:
    text = f"{title} {summary or ''}".lower()
    positive = {"profit", "growth", "upgrade", "beat", "record", "expansion", "win", "award"}
    negative = {"loss", "decline", "downgrade", "miss", "fraud", "penalty", "default", "cut"}
    pos = sum(1 for w in positive if w in text)
    neg = sum(1 for w in negative if w in text)
    if pos > neg:
        return "positive"
    if neg > pos:
        return "negative"
    return "neutral"


def _clean_html(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text).strip()
