import csv
import io
import os
import re
import subprocess

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("REAL_WAREHOUSE") != "1", reason="cần cụm thật: REAL_WAREHOUSE=1")

BUCKET = "lakehouse"
TEST_PREFIX = "tmp_rewrite_test/landing"
NAMESPACE = "rewrite_test"
RUN_DATE = "2026-10-30"
SOURCE_RUN = f"dt={RUN_DATE}/slot=manual/backfill/"
TEST_RUN = f"dt={RUN_DATE}/slot=sharadar_1745/incremental/"
SLOT = "sharadar_1745"
PROMPT = re.compile(r"^\d+: jdbc:hive2://\S+>\s*(\. \. \. \. >\s*)?")
TABLES = ["raw_sharadar_tickers", "raw_sharadar_events", "raw_sharadar_events__unresolved", "raw_load_log"]


def sql(statement: str) -> list[list[str]]:
    result = subprocess.run(
        ["docker", "exec", "spark-thriftserver", "beeline", "-u", "jdbc:hive2://localhost:10000", "--silent=true",
         "--outputformat=tsv2", "--showHeader=false", "-e", statement],
        capture_output=True, text=True, check=True,
    )
    lines = (PROMPT.sub("", line) for line in result.stdout.splitlines())
    return [line.split("\t") for line in lines if line.strip()]


def count(statement: str) -> int:
    return int(sql(statement)[0][0])


def load(endpoint: str) -> str:
    result = subprocess.run(
        ["docker", "exec", "spark-master", "spark-submit", "--master", "spark://spark-master:7077",
         "--conf", "spark.cores.max=1", "--conf", "spark.executor.memory=4g", "--driver-memory", "512m",
         "/workspace/pipelines/raw/run_batch.py", "--contracts-root", "/workspace/contracts/raw",
         "--contract", f"/workspace/contracts/raw/sharadar/raw_sharadar_{endpoint}.schema.yaml",
         "--target-namespace", NAMESPACE, "--landing-root", f"s3a://{BUCKET}/{TEST_PREFIX}",
         "--slot-id", SLOT, "--run-date", RUN_DATE],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-3000:]
    return result.stdout


def run_logged(table: str) -> tuple[int, str]:
    rows = sql(f"select count(*), cast(max(applied_at) as string) from lakehouse.{NAMESPACE}.raw_load_log "
               f"where target_table = '{NAMESPACE}.{table}'")
    return int(rows[0][0]), rows[0][1]


@pytest.fixture(scope="module")
def s3():
    import boto3

    return boto3.client("s3", endpoint_url=os.environ["AWS_ENDPOINT_URL"])


def run_prefix(endpoint: str, root: str = TEST_PREFIX) -> str:
    return f"{root}/sharadar/{endpoint}/{TEST_RUN}"


def list_keys(s3, prefix: str) -> list[str]:
    pages = s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=prefix)
    return [obj["Key"] for page in pages for obj in page.get("Contents", [])]


def rewrite_marker(s3, endpoint: str) -> None:
    key = run_prefix(endpoint) + "_SUCCESS.json"
    body = s3.get_object(Bucket=BUCKET, Key=key)["Body"].read()
    s3.put_object(Bucket=BUCKET, Key=key, Body=body)


@pytest.fixture(scope="module")
def sandbox(s3):
    assert not _namespace_exists(), f"namespace {NAMESPACE} còn sót từ lượt trước, kiểm tra rồi dọn tay"
    for endpoint in ("tickers", "events"):
        for key in list_keys(s3, f"landing/sharadar/{endpoint}/{SOURCE_RUN}"):
            target = key.replace("landing/", f"{TEST_PREFIX}/", 1).replace(SOURCE_RUN, TEST_RUN)
            if key.endswith(".json"):
                body = s3.get_object(Bucket=BUCKET, Key=key)["Body"].read().decode("utf-8")
                body = (body.replace("slot=manual/backfill", "slot=sharadar_1745/incremental")
                        .replace('"manual"', f'"{SLOT}"').replace('"backfill"', '"incremental"'))
                s3.put_object(Bucket=BUCKET, Key=target, Body=body.encode("utf-8"))
            else:
                s3.copy_object(Bucket=BUCKET, Key=target, CopySource={"Bucket": BUCKET, "Key": key})
    yield
    for table in TABLES:
        full = f"lakehouse.{NAMESPACE}.{table}"
        if _table_exists(table):
            location = [r for r in sql(f"describe table extended {full}") if r[0] == "Location"][0][1]
            assert f"/{NAMESPACE}.db/" in location, location
            sql(f"drop table {full} purge")
    if _namespace_exists():
        sql(f"drop namespace lakehouse.{NAMESPACE}")
    keys = list_keys(s3, "tmp_rewrite_test/")
    for start in range(0, len(keys), 1000):
        s3.delete_objects(Bucket=BUCKET, Delete={"Objects": [{"Key": k} for k in keys[start:start + 1000]]})


def _namespace_exists() -> bool:
    return [NAMESPACE] in sql("show namespaces in lakehouse")


def _table_exists(table: str) -> bool:
    return _namespace_exists() and any(r[1] == table for r in sql(f"show tables in lakehouse.{NAMESPACE}"))


def test_rewritten_tickers_landing_replaces_the_old_version(s3, sandbox) -> None:
    load("tickers")
    table = f"lakehouse.{NAMESPACE}.raw_sharadar_tickers"
    runs_before, applied_before = run_logged("raw_sharadar_tickers")
    assert runs_before == 1

    assert "already holds every completed landing run" in load("tickers")
    assert run_logged("raw_sharadar_tickers") == (1, applied_before)

    prefix = run_prefix("tickers")
    raw = s3.get_object(Bucket=BUCKET, Key=prefix + "tickers.csv")["Body"].read().decode("utf-8")
    rows = list(csv.DictReader(io.StringIO(raw)))
    target = next(r for r in rows if r["table"] == "SEP" and r["lastpricedate"] == "2026-10-29")
    target["lastpricedate"] = "2026-10-30"
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    s3.put_object(Bucket=BUCKET, Key=prefix + "tickers.csv", Body=out.getvalue().encode("utf-8"))
    rewrite_marker(s3, "tickers")

    assert "landing was rewritten" in load("tickers")
    runs_after, applied_after = run_logged("raw_sharadar_tickers")
    assert runs_after == 1
    assert applied_after > applied_before
    current = sql(f"select cast(lastpricedate as string) from {table} "
                  f"where permaticker = {target['permaticker']} and source_table = 'SEP' and valid_to_run is null")
    assert current == [["2026-10-30"]]

    assert "already holds every completed landing run" in load("tickers")


def test_reapplied_run_does_not_duplicate_unresolved_rows(s3, sandbox) -> None:
    load("events")
    table = f"lakehouse.{NAMESPACE}.raw_sharadar_events__unresolved"
    first = count(f"select count(*) from {table}")
    assert first > 0

    rewrite_marker(s3, "events")
    assert "landing was rewritten" in load("events")

    assert count(f"select count(*) from {table}") == first
    assert run_logged("raw_sharadar_events")[0] == 1


def test_no_baseline_alert_on_the_rebuilt_warehouse() -> None:
    import datetime as dt

    from pipelines.raw.unresolved_alert import unresolved_alerts

    rows = [
        {"target_table": r[0], "run_date": dt.date.fromisoformat(r[1]), "slot_id": r[2],
         "rows_delivered": int(r[3]), "rows_unresolved": int(r[4])}
        for r in sql("select target_table, cast(run_date as string), slot_id, rows_delivered, rows_unresolved "
                     "from lakehouse.raw.raw_load_log")
    ]
    assert len(rows) >= 12
    assert unresolved_alerts(rows, dt.date.fromisoformat(RUN_DATE), "manual") == []
