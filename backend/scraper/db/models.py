from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


class Company(Base):
    __tablename__ = "companies"

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(32), unique=True, index=True, nullable=False)
    screener_id = Column(BigInteger, unique=True, nullable=True)
    warehouse_id = Column(BigInteger, nullable=True)
    name = Column(String(255))
    about = Column(Text)
    website = Column(String(512))
    bse_url = Column(String(512))
    nse_url = Column(String(512))
    screener_url = Column(String(512))
    cmp = Column(Float)
    pe = Column(Float)
    market_cap_cr = Column(Float)
    dividend_yield = Column(Float)
    # Industry medians from screener peers table (Median: N Co.)
    industry_median_pe = Column(Float)
    industry_median_cmp = Column(Float)
    industry_median_mcap_cr = Column(Float)
    industry_peer_count = Column(Integer)
    last_scraped_at = Column(DateTime(timezone=True))
    scrape_status = Column(String(32), default="pending", nullable=False)
    scrape_error = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    ratios = relationship("CompanyRatio", back_populates="company", cascade="all, delete-orphan")
    financials = relationship("FinancialMetric", back_populates="company", cascade="all, delete-orphan")
    yearly_financials = relationship(
        "YearlyFinancial", back_populates="company", cascade="all, delete-orphan"
    )
    documents = relationship("CompanyDocument", back_populates="company", cascade="all, delete-orphan")
    price_points = relationship("PricePoint", back_populates="company", cascade="all, delete-orphan")
    news_articles = relationship("NewsArticle", back_populates="company", cascade="all, delete-orphan")
    document_chunks = relationship("DocumentChunk", back_populates="company", cascade="all, delete-orphan")
    analyses = relationship("AnalysisRun", back_populates="company", cascade="all, delete-orphan")
    reports = relationship("DueDiligenceReport", back_populates="company", cascade="all, delete-orphan")
    peers = relationship("CompanyPeer", back_populates="company", cascade="all, delete-orphan")


class CompanyPeer(Base):
    """Peers for comparison (Anand Rathi list preferred; Screener fallback)."""

    __tablename__ = "company_peers"
    __table_args__ = (
        UniqueConstraint("company_id", "peer_symbol", name="uq_company_peer"),
        Index("ix_company_peers_company", "company_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False)
    peer_symbol = Column(String(32), nullable=False)
    peer_name = Column(String(255))
    rank = Column(Integer)
    cmp = Column(Float)
    pe = Column(Float)
    market_cap_cr = Column(Float)
    dividend_yield = Column(Float)
    np_qtr = Column(Float)
    qtr_profit_var = Column(Float)
    sales_qtr = Column(Float)
    qtr_sales_var = Column(Float)
    roce = Column(Float)
    source = Column(String(32))  # anand_rathi | screener
    scraped_at = Column(DateTime(timezone=True), server_default=func.now())

    company = relationship("Company", back_populates="peers")


class CompanyRatio(Base):
    __tablename__ = "company_ratios"
    __table_args__ = (UniqueConstraint("company_id", "ratio_name", "scraped_at", name="uq_company_ratio_snapshot"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="CASCADE"), index=True, nullable=False)
    ratio_name = Column(String(128), nullable=False)
    ratio_value = Column(String(128))
    scraped_at = Column(DateTime(timezone=True), server_default=func.now())

    company = relationship("Company", back_populates="ratios")


class FinancialMetric(Base):
    __tablename__ = "financial_metrics"
    __table_args__ = (
        UniqueConstraint("company_id", "section", "metric", "period", name="uq_financial_metric"),
        Index("ix_financial_company_section", "company_id", "section"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="CASCADE"), index=True, nullable=False)
    section = Column(String(64), nullable=False)
    metric = Column(String(255), nullable=False)
    period = Column(String(32), nullable=False)
    value_raw = Column(String(64))
    value_numeric = Column(Float)

    company = relationship("Company", back_populates="financials")


class YearlyFinancial(Base):
    """Full annual Sales/PAT history, stored separately by accounting basis."""

    __tablename__ = "yearly_financials"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "basis", "year", name="uq_yearly_financial_company_basis_year"
        ),
        Index("ix_yearly_financial_company_year", "company_id", "year"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    company_id = Column(
        Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    year = Column(Integer, nullable=False)
    period = Column(String(32), nullable=False)
    sales = Column(Float)
    pat = Column(Float)
    basis = Column(String(16), nullable=False, default="standalone")
    scraped_at = Column(DateTime(timezone=True), server_default=func.now())

    company = relationship("Company", back_populates="yearly_financials")


class CompanyDocument(Base):
    __tablename__ = "company_documents"
    __table_args__ = (UniqueConstraint("company_id", "url", name="uq_company_document_url"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="CASCADE"), index=True, nullable=False)
    doc_type = Column(String(64), nullable=False)
    title = Column(String(512), nullable=False)
    url = Column(String(1024), nullable=False)
    meta = Column(Text)
    financial_year = Column(String(16))
    document_date = Column(Date)
    fiscal_period = Column(String(16))
    source = Column(String(32))
    local_path = Column(String(1024))
    scraped_at = Column(DateTime(timezone=True), server_default=func.now())

    company = relationship("Company", back_populates="documents")


class NewsArticle(Base):
    __tablename__ = "news_articles"
    __table_args__ = (UniqueConstraint("company_id", "url", name="uq_news_url"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="CASCADE"), index=True, nullable=False)
    title = Column(String(512), nullable=False)
    summary = Column(Text)
    url = Column(String(1024), nullable=False)
    source = Column(String(64))
    category = Column(String(64), default="announcement")
    sentiment = Column(String(16), default="neutral")
    published_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    company = relationship("Company", back_populates="news_articles")


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint("company_id", "source_doc_id", "chunk_index", name="uq_doc_chunk"),
        Index("ix_chunk_company", "company_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="CASCADE"), index=True, nullable=False)
    source_doc_id = Column(Integer, ForeignKey("company_documents.id", ondelete="SET NULL"), nullable=True)
    qdrant_point_id = Column(String(64), unique=True, index=True)
    doc_type = Column(String(64))
    chunk_index = Column(Integer, nullable=False)
    content = Column(Text, nullable=False)
    token_count = Column(Integer)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    company = relationship("Company", back_populates="document_chunks")


class AnalysisRun(Base):
    __tablename__ = "analysis_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="CASCADE"), index=True, nullable=False)
    status = Column(String(32), default="pending")
    financial_summary = Column(Text)
    governance_summary = Column(Text)
    news_summary = Column(Text)
    competitor_summary = Column(Text)
    risk_summary = Column(Text)
    recommendation = Column(String(32))
    target_view = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    company = relationship("Company", back_populates="analyses")


class DueDiligenceReport(Base):
    __tablename__ = "due_diligence_reports"

    id = Column(Integer, primary_key=True, autoincrement=True)
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="CASCADE"), index=True, nullable=False)
    analysis_run_id = Column(Integer, ForeignKey("analysis_runs.id", ondelete="SET NULL"), nullable=True)
    title = Column(String(512))
    rating = Column(String(32))
    cmp = Column(Float)
    target_price = Column(Float)
    content_json = Column(Text)
    pdf_path = Column(String(1024))
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    company = relationship("Company", back_populates="reports")


class PricePoint(Base):
    __tablename__ = "price_points"
    __table_args__ = (
        UniqueConstraint("company_id", "trade_date", "metric", name="uq_price_point"),
        Index("ix_price_company_date", "company_id", "trade_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="CASCADE"), index=True, nullable=False)
    trade_date = Column(Date, nullable=False)
    metric = Column(String(64), default="Price", nullable=False)
    value = Column(Float, nullable=False)

    company = relationship("Company", back_populates="price_points")


class ScrapeLog(Base):
    __tablename__ = "scrape_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_type = Column(String(64), nullable=False)
    symbol = Column(String(32))
    status = Column(String(32), nullable=False)
    message = Column(Text)
    records_written = Column(Integer)
    started_at = Column(DateTime(timezone=True), server_default=func.now())
    finished_at = Column(DateTime(timezone=True))
