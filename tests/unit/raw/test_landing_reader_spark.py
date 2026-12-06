import json
from pathlib import Path

import pytest

pytest.importorskip("pyspark", reason="read_json_objects requires pyspark and Hadoop FileSystem")

from pyspark.sql import SparkSession  # noqa: E402

from pipelines.raw.landing_reader import read_json_objects  # noqa: E402


@pytest.fixture(scope="module")
def spark():
    session = (
        SparkSession.builder.master("local[1]")
        .appName("test_landing_reader_spark")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.shuffle.partitions", "1")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.ansi.enabled", "false")
        .getOrCreate()
    )
    yield session
    session.stop()


def test_read_json_objects_reads_success_and_meta_files(spark: SparkSession, tmp_path: Path) -> None:
    success_file = tmp_path / "_SUCCESS.json"
    success_content = {
        "source": "fred",
        "endpoint": "series_observations",
        "mode": "incremental",
        "status": "completed",
    }
    success_file.write_text(json.dumps(success_content), encoding="utf-8")

    meta_file = tmp_path / "x.meta.json"
    meta_content = {
        "requested_at": "2026-10-14T08:00:00Z",
        "row_count": 100,
        "header": ["date", "value"],
    }
    meta_file.write_text(json.dumps(meta_content), encoding="utf-8")

    paths = [str(success_file), str(meta_file)]
    results = read_json_objects(spark, paths)

    assert set(results.keys()) == set(paths)
    assert results[str(success_file)] == success_content
    assert results[str(meta_file)] == meta_content


def test_read_json_objects_empty_paths(spark: SparkSession) -> None:
    assert read_json_objects(spark, []) == {}
