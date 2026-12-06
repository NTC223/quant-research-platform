import pytest

from packages.common.run_manifest import RunManifest
from pipelines.landing.http_client import ApiResponse
from pipelines.landing.run_batch import build_selection, record_output, selected_sources


def test_selected_sources_rejects_unknown_source() -> None:
    config = {"sources": {"sharadar": {}, "fred": {}}}

    with pytest.raises(ValueError, match=r"unknown source\(s\): missing"):
        selected_sources(config, ["sharadar", "missing"])


def test_build_selection_rejects_endpoint_unknown_to_all_selected_sources() -> None:
    config = {"sources": {"sharadar": {"endpoints": {"tickers": {}}}}}

    with pytest.raises(ValueError, match=r"unknown endpoint\(s\): missing"):
        build_selection(config, ["sharadar"], ["tickers", "missing"])


def test_build_selection_matches_endpoint_across_sources() -> None:
    config = {
        "sources": {
            "sharadar": {"endpoints": {"tickers": {}}},
            "fred": {"endpoints": {"series_observations": {}}},
        }
    }

    assert build_selection(config, [], ["tickers"]) == [("sharadar", ["tickers"])]


def test_record_output_returns_the_error_class_for_a_non_2xx_response() -> None:
    manifest = RunManifest(run_type="landing", run_date="2026-01-01")
    response = ApiResponse(
        status=429,
        payload={"raw_body": "Too Many Requests"},
        error="HTTP 429",
        size_bytes=64,
    )

    is_ok, error_class = record_output(
        manifest, "sharadar", "tickers", {}, {}, "landing/sharadar/tickers/x.csv", response
    )

    assert is_ok is False
    assert error_class == "quota_exhausted"
    assert manifest.failures[-1]["error_class"] == "quota_exhausted"


def test_record_output_returns_no_error_class_for_a_successful_response() -> None:
    manifest = RunManifest(run_type="landing", run_date="2026-01-01")
    response = ApiResponse(status=200, payload=[{"a": 1}], size_bytes=32)

    is_ok, error_class = record_output(
        manifest, "sharadar", "tickers", {}, {}, "landing/sharadar/tickers/x.csv", response
    )

    assert is_ok is True
    assert error_class is None
