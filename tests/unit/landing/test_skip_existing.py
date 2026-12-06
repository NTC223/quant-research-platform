import json
import sys

import pipelines.landing.ingest as ingest_module
import pipelines.landing.run_batch as run_batch_module
from packages.common.run_manifest import discover_manifest_paths, load_manifest
from pipelines.landing.http_client import ApiResponse
from pipelines.landing.object_store import object_exists

YAML = """
version: 1
defaults:
  request: {timeout_seconds: 30, max_retries: 0}
  landing:
    bucket: lakehouse
    prefix: landing
    object_template: "{prefix}/{source}/{endpoint}/dt={run_date}/{partition_key}.json"
runtime_sets:
  fred_macro_series: [DFF, SOFR]
sources:
  fred:
    base_url: https://example.invalid/fred
    auth: {type: query_param, param_name: api_key, env_var: FRED_API_KEY}
    rate_limit: {request_delay_seconds: 0}
    endpoints:
      series_observations:
        path: /series/observations
        scope: macro_series
        runtime_set: fred_macro_series
        enabled: true
        params: {series_id: "{series_id}"}
        landing: {partition_key: "{series_id}"}
"""


def _run(monkeypatch, tmp_path, responder, *extra):
    monkeypatch.setenv("FRED_API_KEY", "k")
    calls = []

    def fake_fetch(url, timeout_seconds, **kwargs):
        calls.append(url)
        return responder(url)

    monkeypatch.setattr(ingest_module, "fetch_json", fake_fetch)
    config_path = tmp_path / "ds.yaml"
    config_path.write_text(YAML, encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [
        "run_batch.py", "--config", str(config_path), "--source", "fred",
        "--series-id", "DFF", "--series-id", "SOFR", "--write-target", "local",
        "--landing-root", str(tmp_path / "landing"), "--run-date", "2026-10-01",
        "--manifest-root", str(tmp_path / "m"), *extra,
    ])
    run_batch_module.main()
    return calls


def test_rerun_with_skip_existing_does_not_refetch_2xx_but_retries_non_2xx(monkeypatch, tmp_path) -> None:
    _run(monkeypatch, tmp_path,
         lambda url: ApiResponse(status=200 if "DFF" in url else 500, payload=[{"s": 1}]))
    calls = _run(monkeypatch, tmp_path,
                 lambda url: ApiResponse(status=200, payload=[{"s": 1}]), "--skip-existing")

    assert len(calls) == 1 and "SOFR" in calls[0]
    manifests = sorted(discover_manifest_paths(tmp_path / "m"))
    statuses = {load_manifest(p)["metrics"].get("existing_objects") for p in manifests}
    assert 1 in statuses


def test_without_skip_existing_everything_is_refetched(monkeypatch, tmp_path) -> None:
    _run(monkeypatch, tmp_path, lambda url: ApiResponse(status=200, payload=[1]))
    calls = _run(monkeypatch, tmp_path, lambda url: ApiResponse(status=200, payload=[1]))
    assert len(calls) == 2


def test_object_exists_local(tmp_path) -> None:
    key = "landing/fred/series_observations/dt=2026-10-01/DFF.json"
    assert object_exists("local", str(tmp_path), "lakehouse", key) is False
    (tmp_path / key).parent.mkdir(parents=True)
    (tmp_path / key).write_text("{}")
    assert object_exists("local", str(tmp_path), "lakehouse", key) is True


def test_object_exists_both_requires_both_copies(monkeypatch, tmp_path) -> None:
    import pipelines.landing.object_store as store
    key = "landing/fred/series_observations/dt=2026-10-01/DFF.json"
    (tmp_path / key).parent.mkdir(parents=True)
    (tmp_path / key).write_text("{}")
    monkeypatch.setattr(store, "_minio_object_exists", lambda bucket, object_key: False)
    assert object_exists("both", str(tmp_path), "lakehouse", key) is False
    monkeypatch.setattr(store, "_minio_object_exists", lambda bucket, object_key: True)
    assert object_exists("both", str(tmp_path), "lakehouse", key) is True


def test_write_target_both_writes_local_then_minio(monkeypatch, tmp_path) -> None:
    written = []
    monkeypatch.setattr(ingest_module, "write_minio_json",
                        lambda bucket, object_key, data: written.append(object_key) or f"s3://{bucket}/{object_key}")
    path = ingest_module.write_envelope("both", str(tmp_path), "lakehouse", "a/b.json", {"x": 1})
    assert path == "s3://lakehouse/a/b.json"
    assert json.loads((tmp_path / "a/b.json").read_text()) == {"x": 1}
    assert written == ["a/b.json"]
