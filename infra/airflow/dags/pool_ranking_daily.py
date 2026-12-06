import pendulum
from airflow import DAG
from airflow.operators.bash import BashOperator
from airflow.sdk import Asset
from alerting import default_args

POOL_DAY_DONE = Asset("dataset://pool/day_complete")
RANKING_DONE = Asset("dataset://pool/ranking_complete")

POOL_DAY_RUN_DATE_EXPR = (
    "{{ (triggering_asset_events.values() | first | first).extra['run_date'] }}"
)

with DAG(
    dag_id="pool_ranking_daily",
    schedule=[POOL_DAY_DONE],
    start_date=pendulum.datetime(2026, 9, 14, tz="UTC"),
    catchup=False,
    max_active_runs=1,
    default_args=default_args(timeout_minutes=30, retries=0),
    tags=["pool", "b3"],
    is_paused_upon_creation=False,
) as dag:
    rank_job = BashOperator(
        task_id="rank_job",
        bash_command=f"docker exec pool-runner python -m app.pool.rank_cli --logical-date {POOL_DAY_RUN_DATE_EXPR}",
        outlets=[RANKING_DONE],
    )
