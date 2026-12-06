from __future__ import annotations

import pendulum
from airflow.models import DAG
from airflow.operators.bash import BashOperator
from airflow.timetables.trigger import CronTriggerTimetable
from alerting import default_args

with DAG(
    dag_id="challenge_points_daily",
    schedule=CronTriggerTimetable("0 3 * * *", timezone="America/New_York"),
    start_date=pendulum.datetime(2026, 10, 20, tz="America/New_York"),
    catchup=False,
    max_active_runs=1,
    default_args=default_args(timeout_minutes=30, retries=0),
    tags=["challenge", "p3-v2"],
    is_paused_upon_creation=False,
) as dag:
    challenge_daily_job = BashOperator(
        task_id="challenge_points_daily_job",
        bash_command=(
            "docker exec pool-runner python -m app.challenge.daily_points "
            "--et-date {{ (logical_date.in_timezone('America/New_York') - macros.timedelta(days=1)).strftime('%Y-%m-%d') }}"
        ),
    )
