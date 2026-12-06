import sys
import pytest

pyspark = pytest.importorskip("pyspark", reason="pipelines/raw/landing_reader.py imports pyspark.sql")

from pipelines.raw import landing_reader, run_batch  # noqa: E402


def test_build_landing_path_custom_root():
    path = landing_reader.build_landing_path("sharadar", "stocks", "2026-10-13", landing_root="file:///tmp/x")
    assert path == "file:///tmp/x/sharadar/stocks/dt=2026-10-13"


def test_build_endpoint_path_custom_root():
    path = landing_reader.build_endpoint_path("sharadar", "stocks", landing_root="file:///tmp/x")
    assert path == "file:///tmp/x/sharadar/stocks"


def test_landing_paths_default_root():
    dt_path = landing_reader.build_landing_path("sharadar", "stocks", "2026-10-13")
    assert dt_path == "s3a://lakehouse/landing/sharadar/stocks/dt=2026-10-13"
    ep_path = landing_reader.build_endpoint_path("sharadar", "stocks")
    assert ep_path == "s3a://lakehouse/landing/sharadar/stocks"


def test_run_batch_parse_args_landing_root(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["run_batch.py", "--run-date", "2026-10-13"])
    args = run_batch.parse_args()
    assert args.landing_root == "s3a://lakehouse/landing"

    monkeypatch.setattr(sys, "argv", ["run_batch.py", "--run-date", "2026-10-13", "--landing-root", "file:///tmp/x"])
    args_custom = run_batch.parse_args()
    assert args_custom.landing_root == "file:///tmp/x"
