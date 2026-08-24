from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator

default_args = {
    "owner": "duediligence",
    "retries": 1,
    "retry_delay": timedelta(minutes=5),
}


def ingest_successful_companies(**context):
    from sqlalchemy import select

    from app.ingestion.pipeline import IngestionPipeline
    from app.graph.builder import GraphBuilder
    from scraper.db.models import Company
    from scraper.db.session import init_db, get_session_factory

    init_db()
    session = get_session_factory()()
    symbols = list(
        session.scalars(
            select(Company.symbol).where(Company.scrape_status == "success").limit(10)
        )
    )
    session.close()

    pipeline = IngestionPipeline()
    graph = GraphBuilder()
    for symbol in symbols:
        pipeline.ingest_company(symbol)
        graph.build_for_company(symbol)


with DAG(
    dag_id="ingest_and_graph",
    default_args=default_args,
    schedule_interval="0 4 * * *",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    tags=["ingestion", "qdrant", "neo4j"],
) as dag:
    PythonOperator(task_id="ingest_and_build_graph", python_callable=ingest_successful_companies)
