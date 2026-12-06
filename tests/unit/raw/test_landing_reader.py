import pytest

pyspark = pytest.importorskip("pyspark", reason="pipelines/raw/landing_reader.py imports pyspark.sql")

from pipelines.raw.landing_reader import build_landing_path  # noqa: E402


def test_build_landing_path_returns_a_bare_directory_with_no_json_glob_suffix() -> None:
    path = build_landing_path(source="fred", endpoint="series_observations", run_date="2026-08-12")

    assert path == "s3a://lakehouse/landing/fred/series_observations/dt=2026-08-12"
    assert "*" not in path
    assert not path.endswith(".json")


def test_build_landing_path_is_scoped_to_exactly_one_source_endpoint_run_date() -> None:
    path = build_landing_path(source="fred", endpoint="series_observations", run_date="2026-08-12")

    assert path.endswith("dt=2026-08-12")
    assert "__non_2xx" not in path
