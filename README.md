# AI Financial Due Diligence Platform

Full-stack AI platform for automated financial due diligence on NSE/BSE listed companies.

## Architecture (8-step pipeline)

| Step | Component | Technology |
|------|-----------|------------|
| 1 | Data collection | screener.in scraper (reports, filings, announcements) |
| 2 | Structured storage | PostgreSQL |
| 3 | Document RAG | PDF chunking + Ollama embeddings → Qdrant |
| 4 | Knowledge graph | Neo4j (company, metrics, documents, news, peers) |
| 5 | Q&A | RAG over documents + financials + news |
| 6 | Multi-agent analysis | LangGraph (Financial, Governance, News, Competitor, Risk) |
| 7 | Report generation | PDF due diligence report |
| 8 | Dashboard | React + MUI + React Flow |

## Prerequisites

- Docker Desktop (8 GB+ RAM)
- **Groq API key** in `.env` (`GROQ_API_KEY`) for chat / multi-agent analysis
  (`llama-3.3-70b-versatile` via `https://api.groq.com/openai/v1`)
- Embeddings use **FastEmbed** inside Docker (no local Ollama required)
- **PDF storage:** local disk by default, or **AWS S3** (`STORAGE_BACKEND=s3`) for industry-standard object storage
- **Live CMP:** dashboard polls `/api/companies/{symbol}/quote/live` every ~20s (Yahoo Finance `.NS`/`.BO`, screener.in fallback)

## AWS S3 PDF storage (optional)

New AWS accounts include an **S3 free tier** (typically 12 months / ~5 GB). After that, standard S3 pricing applies.

1. Create an S3 bucket (e.g. `duediligence-docs`) in your region (`ap-south-1` recommended for India).
2. Create an IAM user with `s3:PutObject`, `s3:GetObject`, `s3:HeadObject`, `s3:ListBucket` on that bucket.
3. In `.env`:

```env
STORAGE_BACKEND=s3
S3_BUCKET=duediligence-docs
S3_REGION=ap-south-1
S3_PREFIX=duediligence
AWS_ACCESS_KEY_ID=AKIA...
AWS_SECRET_ACCESS_KEY=...
S3_ENDPOINT_URL=
```

4. Rebuild/restart the API, then **Download PDFs** — objects land at  
   `s3://<bucket>/duediligence/companies/<SYMBOL>/...`  
5. Ingest fetches PDFs from S3 in real time for chunking/embeddings.

Leave `STORAGE_BACKEND=local` for fully offline/dev use (no AWS charges).

## Quick start

```powershell
cd D:\CDAC\AI_duedeligence_proj
copy .env.example .env

# Core infrastructure
docker compose up -d postgres qdrant neo4j api frontend

# Apply database migrations (also runs automatically on API startup)
docker compose exec api alembic upgrade head

# Optional: Airflow for scheduled scraping/ingestion
docker compose up airflow-init
docker compose up -d airflow-webserver airflow-scheduler
```

### Database migrations (Alembic)

Schema is managed with **Alembic**, not `create_all()` / raw `ALTER TABLE`.

```powershell
# From host (PYTHONPATH must include backend)
cd backend
$env:PYTHONPATH="."
alembic upgrade head

# Or inside the API container
docker compose exec api alembic upgrade head

# Create a new revision after model changes
docker compose exec api alembic revision --autogenerate -m "describe change"
docker compose exec api alembic upgrade head
```

**Existing databases** already created with the old `init_db()` / `create_all()` path should be stamped once so Alembic does not try to recreate tables:

```powershell
docker compose exec api alembic stamp head
```

Migration files live in `backend/alembic/versions/`.

### URLs

| Service | URL |
|---------|-----|
| **React Dashboard** | http://localhost:5173 |
| **FastAPI** | http://localhost:8000/docs |
| **Airflow** | http://localhost:8080 (admin/admin) |
| **Neo4j Browser** | http://localhost:7474 (neo4j / duediligence_graph) |
| **Qdrant** | http://localhost:6333/dashboard |

## Workflow for a company (e.g. INDHOTEL)

```powershell
# 1. Scrape metadata (if not done)
docker compose run --rm scraper python -m scraper.cli scrape --symbol INDHOTEL

# 2. Download annual reports + concalls
docker compose run --rm scraper python -m scraper.cli download-documents `
  --symbol INDHOTEL --doc-types annual_report,concall

# 3. Ingest → Qdrant + Neo4j (via API)
curl -X POST http://localhost:8000/api/companies/INDHOTEL/ingest

# 4. Generate multi-agent report
curl -X POST http://localhost:8000/api/companies/INDHOTEL/analyze

# 5. Ask questions (RAG — from all data, NOT the report)
curl -X POST http://localhost:8000/api/chat `
  -H "Content-Type: application/json" `
  -d "{\"symbol\":\"INDHOTEL\",\"question\":\"Why was profit lower this quarter?\"}"
```

Or use the **React dashboard**: select company → **Ingest Docs** → **AI Chat** / **Generate Report**.

## AI Chat vs Report

- **Report** = one-time synthesized output from 5 agents (Financial, Governance, News, Competitor, Risk)
- **AI Chat** = live Q&A querying **PostgreSQL financials + Qdrant documents + news table** — independent of the report

## Project structure

```
backend/
  scraper/          # screener.in scraping (phase 1)
  app/
    ingestion/      # PDF extract, chunk, embed, Qdrant
    rag/            # RAG retrieval + chat
    graph/          # Neo4j builder
    agents/         # LangGraph multi-agent
    reports/        # PDF generator
    main.py         # FastAPI
frontend/           # React dashboard
airflow/dags/       # Scheduled scrape + ingest
```

## News handling

- BSE/NSE **announcements** from screener.in → `news_articles` table
- Linked in **Neo4j** as `NewsEvent` nodes
- Included in **RAG context** and **News Agent**
- Future: Google News / Moneycontrol RSS (extensible via `app/news/`)

## Rate limiting (scraper)

See scraper section — use `--start-page` to resume universe sync (214 pages max).
