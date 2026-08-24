"""
Unified application settings — single source of truth for API + scraper.

Access via namespaces:
  get_settings().db.url
  get_settings().scraper.base_url
  get_settings().api.cors_origin_list
  get_settings().qdrant.url
  get_settings().neo4j.uri
  get_settings().llm.base_url
  get_settings().ingestion.chunk_size

Environment variables remain flat (DATABASE_URL, SCREENER_BASE_URL, …)
so existing .env / docker-compose files keep working.
"""

from __future__ import annotations

from functools import cached_property, lru_cache

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


# ---------------------------------------------------------------------------
# Namespace models (immutable views over the root settings)
# ---------------------------------------------------------------------------


class DatabaseSettings(BaseModel):
    url: str


class ScraperSettings(BaseModel):
    base_url: str
    request_delay_seconds: float
    max_retries: int
    rate_limit_wait_seconds: float
    stock_screen_id: int
    stock_screen_slug: str
    page_size: int
    user_agent: str
    raw_data_dir: str
    scrape_batch_size: int


class ApiSettings(BaseModel):
    cors_origins: str
    demo_company_symbol: str
    public_api_url: str
    reports_dir: str

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


class QdrantSettings(BaseModel):
    url: str
    collection: str
    dashboard_url: str


class Neo4jSettings(BaseModel):
    uri: str
    user: str
    password: str
    browser_url: str


class LLMSettings(BaseModel):
    """Groq OpenAI-compatible chat API (agents + RAG)."""

    api_key: str
    base_url: str
    model: str


class OllamaSettings(BaseModel):
    """Optional local Ollama — used only as embedding fallback."""

    base_url: str
    embed_model: str


class StorageSettings(BaseModel):
    backend: str  # local | s3
    s3_bucket: str
    s3_region: str
    s3_access_key_id: str
    s3_secret_access_key: str
    s3_endpoint_url: str
    s3_prefix: str


class IngestionSettings(BaseModel):
    chunk_size: int
    chunk_overlap: int
    pdf_max_pages_annual: int
    pdf_max_pages_concall: int
    raw_data_dir: str
    rag_top_k: int = 12
    rag_keyword_limit: int = 8


# ---------------------------------------------------------------------------
# Root settings (reads env once)
# ---------------------------------------------------------------------------


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Database
    database_url: str = (
        "postgresql+psycopg2://duediligence:duediligence_secret@localhost:5432/duediligence"
    )

    # Scraper / screener.in
    screener_base_url: str = "https://www.screener.in"
    screener_request_delay_seconds: float = 3.0
    screener_max_retries: int = 8
    screener_rate_limit_wait_seconds: float = 60.0
    screener_stock_screen_id: int = 357649
    screener_stock_screen_slug: str = "all-listed-companies"
    screener_page_size: int = 25
    screener_user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
    scrape_batch_size: int = 25
    raw_data_dir: str = "./data/raw"

    # API / platform
    cors_origins: str = "http://localhost:5173,http://localhost:3000"
    demo_company_symbol: str = "TARACHAND"
    public_api_url: str = "http://localhost:8000"
    reports_dir: str = "./data/reports"

    # Qdrant
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "company_documents"
    qdrant_dashboard_url: str = "http://localhost:6333/dashboard"

    # Neo4j
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "duediligence_graph"
    neo4j_browser_url: str = "http://localhost:7474"

    # Groq LLM (OpenAI-compatible)
    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_llm_model: str = "llama-3.3-70b-versatile"

    # Optional Ollama — embedding fallback only (primary embedder is FastEmbed)
    ollama_base_url: str = "http://localhost:11434"
    ollama_embed_model: str = "nomic-embed-text"

    # Ingestion / RAG
    chunk_size: int = 1000
    chunk_overlap: int = 200
    pdf_max_pages_annual: int = 80
    pdf_max_pages_concall: int = 80
    rag_top_k: int = 12
    rag_keyword_limit: int = 8

    # Document file storage: local | s3 (AWS S3)
    storage_backend: str = "local"
    s3_bucket: str = ""
    s3_region: str = "ap-south-1"
    # Prefer standard AWS env names; also accept S3_* aliases via Field validation below
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""
    s3_endpoint_url: str = ""  # leave empty for real AWS S3
    s3_prefix: str = "duediligence"

    # Company prepare-cache TTL (hours). After this, treat as miss and purge heavy assets (S3/PDFs/chunks).
    cache_ttl_hours: int = 24

    # ----- Namespaces -----

    @cached_property
    def db(self) -> DatabaseSettings:
        return DatabaseSettings(url=self.database_url)

    @cached_property
    def scraper(self) -> ScraperSettings:
        return ScraperSettings(
            base_url=self.screener_base_url,
            request_delay_seconds=self.screener_request_delay_seconds,
            max_retries=self.screener_max_retries,
            rate_limit_wait_seconds=self.screener_rate_limit_wait_seconds,
            stock_screen_id=self.screener_stock_screen_id,
            stock_screen_slug=self.screener_stock_screen_slug,
            page_size=self.screener_page_size,
            user_agent=self.screener_user_agent,
            raw_data_dir=self.raw_data_dir,
            scrape_batch_size=self.scrape_batch_size,
        )

    @cached_property
    def api(self) -> ApiSettings:
        return ApiSettings(
            cors_origins=self.cors_origins,
            demo_company_symbol=self.demo_company_symbol,
            public_api_url=self.public_api_url,
            reports_dir=self.reports_dir,
        )

    @cached_property
    def qdrant(self) -> QdrantSettings:
        return QdrantSettings(
            url=self.qdrant_url,
            collection=self.qdrant_collection,
            dashboard_url=self.qdrant_dashboard_url,
        )

    @cached_property
    def neo4j(self) -> Neo4jSettings:
        return Neo4jSettings(
            uri=self.neo4j_uri,
            user=self.neo4j_user,
            password=self.neo4j_password,
            browser_url=self.neo4j_browser_url,
        )

    @cached_property
    def llm(self) -> LLMSettings:
        return LLMSettings(
            api_key=self.groq_api_key,
            base_url=self.groq_base_url,
            model=self.groq_llm_model,
        )

    @cached_property
    def ollama(self) -> OllamaSettings:
        return OllamaSettings(
            base_url=self.ollama_base_url,
            embed_model=self.ollama_embed_model,
        )

    @cached_property
    def storage(self) -> StorageSettings:
        return StorageSettings(
            backend=self.storage_backend,
            s3_bucket=self.s3_bucket,
            s3_region=self.s3_region,
            s3_access_key_id=self.aws_access_key_id or self.s3_access_key_id,
            s3_secret_access_key=self.aws_secret_access_key or self.s3_secret_access_key,
            s3_endpoint_url=self.s3_endpoint_url,
            s3_prefix=self.s3_prefix,
        )

    @cached_property
    def ingestion(self) -> IngestionSettings:
        return IngestionSettings(
            chunk_size=self.chunk_size,
            chunk_overlap=self.chunk_overlap,
            pdf_max_pages_annual=self.pdf_max_pages_annual,
            pdf_max_pages_concall=self.pdf_max_pages_concall,
            raw_data_dir=self.raw_data_dir,
            rag_top_k=self.rag_top_k,
            rag_keyword_limit=self.rag_keyword_limit,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
