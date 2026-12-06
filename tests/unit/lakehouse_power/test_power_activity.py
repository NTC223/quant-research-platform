from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import pytest

from lakehouse_power.components import (
    COMPONENTS,
    Target,
    NAMESPACE,
    ANNOTATION_WOKE_AT,
    THRIFT_APP_NAME,
    SPARK_MASTER_JSON_URL,
    SPARK_THRIFT_APPS_URL,
    SPARK_THRIFT_HOST,
    SPARK_THRIFT_PORT,
    TRINO_BASE_URL,
)
from lakehouse_power.activity import (
    Activity,
    trino_activity,
    spark_activity,
    should_sleep,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def trino_fixture() -> list[dict]:
    with open(FIXTURES_DIR / "trino_v1_query.json", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def spark_master_fixture() -> dict:
    with open(FIXTURES_DIR / "spark_master_json.json", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def spark_thrift_jobs_fixture() -> list[dict]:
    with open(FIXTURES_DIR / "spark_thrift_jobs.json", encoding="utf-8") as f:
        return json.load(f)


def test_component_order():
    spark = COMPONENTS["spark"]
    assert [t.name for t in spark.targets] == [
        "spark-master",
        "spark-worker",
        "spark-thriftserver",
    ]
    assert [t.kind for t in spark.targets] == [
        "statefulset",
        "statefulset",
        "deployment",
    ]
    assert [t.awake_replicas for t in spark.targets] == [1, 3, 1]

    trino = COMPONENTS["trino"]
    assert trino.targets == (Target("deployment", "alpha-data-trino-coordinator", 1),)


def test_trino_fixture_idle(trino_fixture):
    act = trino_activity(trino_fixture)
    assert act.busy is False
    assert act.last_activity == datetime(2026, 10, 8, 1, 53, 7, 575747, tzinfo=timezone.utc)


def test_trino_running_or_queued_is_busy(trino_fixture):
    raw_running = json.loads(json.dumps(trino_fixture))
    raw_running[0]["state"] = "RUNNING"
    assert trino_activity(raw_running).busy is True

    raw_queued = json.loads(json.dumps(trino_fixture))
    raw_queued[0]["state"] = "QUEUED"
    assert trino_activity(raw_queued).busy is True

    raw_failed = json.loads(json.dumps(trino_fixture))
    raw_failed[0]["state"] = "FAILED"
    assert trino_activity(raw_failed).busy is False


def test_trino_empty_list():
    assert trino_activity([]) == Activity(busy=False, last_activity=None)


def test_spark_fixture_idle(spark_master_fixture, spark_thrift_jobs_fixture):
    act = spark_activity(spark_master_fixture, spark_thrift_jobs_fixture)
    assert act.busy is False
    assert act.last_activity == datetime(2026, 10, 8, 1, 53, 26, 307000, tzinfo=timezone.utc)


def test_spark_raw_app_active_is_busy(spark_master_fixture, spark_thrift_jobs_fixture):
    master = json.loads(json.dumps(spark_master_fixture))
    master["activeapps"].append({
        "name": "landing_to_raw_batch",
        "state": "RUNNING",
        "starttime": 1791422012525,
    })
    act = spark_activity(master, spark_thrift_jobs_fixture)
    assert act.busy is True


def test_spark_thrift_job_running_is_busy(spark_master_fixture, spark_thrift_jobs_fixture):
    jobs = json.loads(json.dumps(spark_thrift_jobs_fixture))
    jobs[0]["status"] = "RUNNING"
    act = spark_activity(spark_master_fixture, jobs)
    assert act.busy is True


def test_spark_no_jobs_uses_completedapps(spark_master_fixture):
    act = spark_activity(spark_master_fixture, [])
    assert act.busy is False
    assert act.last_activity == datetime(2026, 10, 8, 1, 30, 12, 12000, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "last_act,now_time,busy,expected",
    [
        (datetime(2026, 10, 8, 1, 10, tzinfo=timezone.utc), datetime(2026, 10, 8, 1, 31, tzinfo=timezone.utc), False, True),
        (datetime(2026, 10, 8, 1, 10, tzinfo=timezone.utc), datetime(2026, 10, 8, 1, 29, tzinfo=timezone.utc), False, False),
        (datetime(2026, 10, 8, 1, 10, tzinfo=timezone.utc), datetime(2026, 10, 8, 3, 0, tzinfo=timezone.utc), True, False),
        (None, datetime(2026, 10, 8, 1, 21, tzinfo=timezone.utc), False, True),
        (datetime(2026, 10, 8, 0, 30, tzinfo=timezone.utc), datetime(2026, 10, 8, 1, 19, tzinfo=timezone.utc), False, False),
    ],
)
def test_should_sleep_table(last_act, now_time, busy, expected):
    woke_at = datetime(2026, 10, 8, 1, 0, tzinfo=timezone.utc)
    activity = Activity(busy=busy, last_activity=last_act)
    assert should_sleep(activity, woke_at, now_time, idle_minutes=20) is expected
