import sys

import pipelines.landing.ingest as ingest_module
import pipelines.landing.run_batch as run_batch_module
from packages.common.run_manifest import load_manifest, discover_manifest_paths
from pipelines.landing.http_client import ApiResponse

ONE_ENDPOINT_YAML = """
sources:
  fred:
    base_url: https://example.test
    auth: {}
    endpoints:
      series_observations:
        path: /series/observations
        scope: reference
        enabled: true
        params: {}
        landing: {partition_key: all}
defaults:
  request: {timeout_seconds: 30}
  landing:
    bucket: lakehouse
    prefix: landing
    object_template: "{prefix}/{source}/{endpoint}/dt={run_date}/{partition_key}.json"
"""


def run_batch_with_status(monkeypatch, tmp_path, status: int):
    config_path = tmp_path / "data_sources.yaml"
    config_path.write_text(ONE_ENDPOINT_YAML, encoding="utf-8")
    monkeypatch.setattr(
        ingest_module,
        "fetch_json",
        lambda url, timeout_seconds: ApiResponse(status=status, payload={"Error Message": "nope"}),
    )
    monkeypatch.setattr(sys, "argv", [
        "run_batch.py",
        "--config", str(config_path),
        "--write-target", "local",
        "--landing-root", str(tmp_path / "landing"),
        "--run-date", "2026-07-29",
        "--manifest-root", str(tmp_path / "manifests"),
        "--continue-on-error",
    ])
    try:
        run_batch_module.main()
    except SystemExit:
        pass
    return load_manifest(discover_manifest_paths(tmp_path / "manifests")[0])


def test_non_2xx_response_is_not_counted_as_a_written_object(monkeypatch, tmp_path) -> None:
    manifest = run_batch_with_status(monkeypatch, tmp_path, status=404)

    assert manifest["metrics"]["non_2xx_objects"] == 1
    assert manifest["metrics"]["written_objects"] == 0
    assert any(output["status"] == "non_2xx" for output in manifest["outputs"])


def test_non_2xx_run_does_not_report_success(monkeypatch, tmp_path) -> None:
    manifest = run_batch_with_status(monkeypatch, tmp_path, status=404)

    assert manifest["status"] == "failed"


def test_2xx_response_still_counts_as_written(monkeypatch, tmp_path) -> None:
    manifest = run_batch_with_status(monkeypatch, tmp_path, status=200)

    assert manifest["metrics"]["written_objects"] == 1
    assert manifest["metrics"]["non_2xx_objects"] == 0
    assert manifest["status"] == "success"
