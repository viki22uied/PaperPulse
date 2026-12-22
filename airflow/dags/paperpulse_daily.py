"""Daily pipeline: load each area from arXiv, rebuild and test the marts,
then write the digest.

If an area still fails after its retries, dbt does not run and the marts keep
yesterday's complete data.
"""

from datetime import datetime, timedelta

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

from paperpulse.warehouse.areas import AREAS

DBT = "cd /opt/paperpulse/warehouse && /opt/dbt/bin/dbt"

with DAG(
    dag_id="paperpulse_daily",
    description="arXiv to Postgres to tested marts",
    schedule="0 7 * * 1-5",  # arXiv announces new papers on weekdays
    start_date=datetime(2026, 1, 1),
    catchup=False,  # each run already looks back several days
    max_active_runs=1,
    default_args={
        "retries": 3,
        "retry_delay": timedelta(minutes=10),
        "retry_exponential_backoff": True,
        "execution_timeout": timedelta(minutes=30),
    },
    tags=["paperpulse"],
) as dag:
    ingest = [
        BashOperator(
            task_id=f"ingest_{area}",
            bash_command=f"paperpulse ingest --area {area}",
            pool="arxiv",  # one slot: arXiv asks for one request at a time
        )
        for area in AREAS
    ]
    freshness = BashOperator(
        task_id="check_freshness", bash_command=f"{DBT} source freshness", retries=0
    )
    # `build` tests each model before the ones that depend on it.
    build = BashOperator(task_id="dbt_build", bash_command=f"{DBT} build", retries=1)

    digest = BashOperator(
        task_id="write_digest", bash_command="paperpulse digest --out /opt/paperpulse/digests"
    )

    ingest >> freshness >> build >> digest
