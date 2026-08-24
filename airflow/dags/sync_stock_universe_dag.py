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


def run_universe_sync(**context):
    from scraper.db.session import init_db
    from scraper.services.universe_sync import UniverseSyncService

    init_db()
    service = UniverseSyncService()
    result = service.sync()
    return result


with DAG(
    dag_id="sync_stock_universe",
    default_args=default_args,
    description="Sync NSE/BSE stock universe from screener.in",
    schedule_interval="0 2 * * 0",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    tags=["scraper", "screener"],
) as dag:
    PythonOperator(
        task_id="sync_stock_universe",
        python_callable=run_universe_sync,
    )
