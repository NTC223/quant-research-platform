import argparse
from datetime import date

import pytest

import pipelines.landing.run_batch as run_batch
from packages.common.run_manifest import RunManifest, discover_manifest_paths, load_manifest
from pipelines.landing.fetchers.base import LandedFile
from pipelines.landing.http_client import ApiResponse
from pipelines.landing.run_batch import ingest_mode_endpoint, parse_args, runtime_values_for_endpoint


def args_for(**overrides) -> argparse.Namespace:
    values = {"mode": "incremental", "skip_existing": False, "write_target": "local", "landing_root": "/tmp/x"}
    values.update(overrides)
    return argparse.Namespace(**values)


def test_parse_args_defaults_to_incremental(monkeypatch) -> None:
    monkeypatch.setattr("sys.argv", ["run_batch"])

    args = parse_args()

    assert args.mode == "incremental"
    assert not hasattr(args, "date_from")


def test_parse_args_rejects_an_unknown_mode(monkeypatch) -> None:
    monkeypatch.setattr("sys.argv", ["run_batch", "--mode", "weekly"])

    with pytest.raises(SystemExit):
        parse_args()


def test_ingest_mode_endpoint_records_each_file_and_the_marker(monkeypatch) -> None:
    captured = {}

    def fake_run(**kwargs):
        captured.update(kwargs)
        marker = {"row_count": 5, "window_floor": "2026-10-03", "file_count": 2}
        files = [
            LandedFile(key="landing/sharadar/stocks/dt=2026-10-05/incremental/page-00000.csv", path="/r/a.csv", row_count=3, content_bytes=30),
            LandedFile(key="landing/sharadar/stocks/dt=2026-10-05/incremental/page-00001.csv", path="/r/b.csv", row_count=2, content_bytes=20),
        ]
        return marker, files

    monkeypatch.setattr(run_batch, "run_mode_endpoint", fake_run)
    manifest = RunManifest(run_type="landing_batch", run_date="2026-10-05")

    paths = ingest_mode_endpoint(args_for(mode="incremental"), {"x": 1}, manifest, "sharadar", "stocks", "2026-10-05")

    assert paths == ["/r/a.csv", "/r/b.csv"]
    assert captured["mode"] == "incremental"
    assert captured["run_date"] == "2026-10-05"
    written = [output for output in manifest.outputs if output["status"] == "written"]
    assert [output["row_count"] for output in written] == [3, 2]
    assert [output["response_bytes"] for output in written] == [30, 20]
    marker_rows = [output for output in manifest.outputs if output["status"] == "success_marker"]
    assert marker_rows == [{
        "source": "sharadar", "endpoint": "stocks", "status": "success_marker", "mode": "incremental",
        "row_count": 5, "window_floor": "2026-10-03",
    }]
    assert manifest.failures == []


def test_ingest_mode_endpoint_refuses_skip_existing(monkeypatch) -> None:
    monkeypatch.setattr(run_batch, "run_mode_endpoint", lambda **kwargs: pytest.fail("must not be called"))
    manifest = RunManifest(run_type="landing_batch", run_date="2026-10-05")

    with pytest.raises(ValueError, match="--skip-existing"):
        ingest_mode_endpoint(args_for(skip_existing=True), {}, manifest, "sharadar", "stocks", "2026-10-05")


def test_macro_series_reads_the_runtime_set_named_by_the_endpoint() -> None:
    config = {"runtime_sets": {"default_macro_series": ["GDP_DEFAULT"], "fred_macro_series": ["DFF", "SOFR"]}}
    endpoint = {
        "scope": "macro_series", "runtime_set": "fred_macro_series",
        "params": {"series_id": "{series_id}"}, "landing": {"partition_key": "{series_id}"},
    }

    values = runtime_values_for_endpoint(
        config=config, endpoint_config=endpoint, symbols=[], series_ids=[],
        runtime_set="default_macro_series", today=date(2026, 10, 5),
    )

    assert [value["series_id"] for value in values] == ["DFF", "SOFR"]


def test_macro_series_without_an_endpoint_runtime_set_keeps_the_cli_default() -> None:
    config = {"runtime_sets": {"default_macro_series": ["GDP_DEFAULT"]}}
    endpoint = {"scope": "macro_series", "params": {}, "landing": {"partition_key": "{series_id}"}}

    values = runtime_values_for_endpoint(
        config=config, endpoint_config=endpoint, symbols=[], series_ids=[],
        runtime_set="default_macro_series", today=date(2026, 10, 5),
    )

    assert [value["series_id"] for value in values] == ["GDP_DEFAULT"]


def test_explicit_series_ids_still_win() -> None:
    config = {"runtime_sets": {"fred_macro_series": ["DFF"]}}
    endpoint = {"scope": "macro_series", "runtime_set": "fred_macro_series", "params": {}, "landing": {"partition_key": "{series_id}"}}

    values = runtime_values_for_endpoint(
        config=config, endpoint_config=endpoint, symbols=[], series_ids=["VIXCLS"],
        runtime_set="default_macro_series", today=date(2026, 10, 5),
    )

    assert [value["series_id"] for value in values] == ["VIXCLS"]


def write_config(tmp_path) -> str:
    import yaml

    config = {
        "defaults": {"request": {"timeout_seconds": 5}, "landing": {"bucket": "b", "prefix": "landing", "object_template": "{prefix}/{source}/{endpoint}/dt={run_date}/{partition_key}.json"}},
        "runtime_sets": {"fred_macro_series": ["DFF"]},
        "sources": {
            "sharadar": {"base_url": "https://x", "endpoints": {"stocks": {
                "path": "/data/stocks", "enabled": True, "landing": {"format": "csv"},
                "modes": {"backfill": {"scope": "bulk_file", "params": {}}, "incremental": {"scope": "bulk_file", "params": {}}},
            }}},
            "fred": {"base_url": "https://y", "endpoints": {"series_observations": {
                "path": "/series/observations", "scope": "macro_series", "runtime_set": "fred_macro_series", "params": {}, "enabled": True, "landing": {"partition_key": "all"},
            }}},
        },
    }
    path = tmp_path / "data_sources.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return str(path)


def run_main(monkeypatch, tmp_path, config_path: str, *extra: str) -> list[tuple[str, str]]:
    called: list[tuple[str, str]] = []

    def fake_run(**kwargs):
        called.append((kwargs["source_name"], kwargs["endpoint_name"]))
        return {"row_count": 0, "window_floor": None, "file_count": 0}, []

    def fake_ingest(**kwargs):
        called.append((kwargs["source_name"], kwargs["endpoint_name"]))
        return str(tmp_path / "fake.json"), ApiResponse(status=200, payload=[], size_bytes=0)

    monkeypatch.setattr(run_batch, "run_mode_endpoint", fake_run)
    monkeypatch.setattr(run_batch, "ingest_one_with_payload", fake_ingest)
    monkeypatch.setattr(
        "sys.argv",
        ["run_batch", "--config", config_path, "--write-target", "local", "--landing-root", str(tmp_path / "root"),
         "--manifest-root", str(tmp_path / "manifests"), "--run-date", "2026-10-05", *extra],
    )
    run_batch.main()
    return called


def test_main_without_source_runs_all_configured_sources(monkeypatch, tmp_path) -> None:
    called = run_main(monkeypatch, tmp_path, write_config(tmp_path))

    assert set(called) == {("sharadar", "stocks"), ("fred", "series_observations")}


def test_main_backfill_skips_endpoints_without_modes(monkeypatch, tmp_path) -> None:
    config_path = write_config(tmp_path)

    called = run_main(monkeypatch, tmp_path, config_path, "--mode", "backfill")

    assert called == [("sharadar", "stocks")]
    manifest = load_manifest(discover_manifest_paths(tmp_path / "manifests")[0])
    fred_output = next(output for output in manifest["outputs"] if output.get("source") == "fred")
    assert fred_output["status"] == "skipped"
    assert fred_output["reason"] == "no backfill mode"
