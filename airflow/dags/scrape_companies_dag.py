from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator

default_args = {
    "owner": "duediligence",
    "depends_on_past": False,
    "email_on_failure": False,
    "email_on_retry": False,
    "retries": 1,
    "retry_delay": timedelta(minutes=10),
}


def run_company_scrape_batch(**context):
    from settings import get_settings
    from scraper.db.session import init_db
    from scraper.services.company_scraper import CompanyScraperService

    init_db()
    settings = get_settings()
    service = CompanyScraperService()
    return service.scrape_stale(limit=settings.scraper.scrape_batch_size, download_pdfs=False)


with DAG(
    dag_id="scrape_companies_daily",
    default_args=default_args,
    description="Scrape pending screener.in company pages into PostgreSQL",
    schedule_interval="0 3 * * *",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    tags=["scraper", "screener"],
) as dag:
    PythonOperator(
        task_id="scrape_company_batch",
        python_callable=run_company_scrape_batch,
    )
