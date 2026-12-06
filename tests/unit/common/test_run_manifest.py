import json
from pathlib import Path

from packages.common.run_manifest import (
    RunManifest,
    discover_manifest_paths,
    manifest_path,
    validate_manifest,
)


def test_success_manifest_records_outputs_metrics_and_duration(tmp_path: Path):
    manifest = RunManifest(
        run_type="landing_batch",
        run_date="2026-06-04",
        inputs={"source": ["othersrc"]},
    )
    manifest.add_output(source="othersrc", endpoint="ohlcv_non_split_adjusted", path="landing/path.json")
    manifest.metrics["written_objects"] = 1
    manifest.finish()

    output_path = manifest.write(manifest_path(tmp_path, manifest))
    stored = json.loads(output_path.read_text(encoding="utf-8"))

    assert stored["schema_version"] == 1
    assert stored["status"] == "success"
    assert stored["duration_seconds"] >= 0
    assert stored["metrics"]["written_objects"] == 1
    assert validate_manifest(stored) == []


def test_failure_manifest_finishes_failed(tmp_path: Path):
    manifest = RunManifest(run_type="raw_batch", run_date="2026-06-04")
    manifest.add_failure(contract="bad.schema.yaml", error="missing landing")
    manifest.finish()
    output_path = manifest.write(manifest_path(tmp_path, manifest))

    stored = json.loads(output_path.read_text(encoding="utf-8"))

    assert stored["status"] == "failed"
    assert stored["failures"] == [{"contract": "bad.schema.yaml", "error": "missing landing"}]
    assert validate_manifest(stored) == []
    assert not output_path.with_suffix(".json.tmp").exists()


def test_validate_manifest_rejects_invalid_semantics():
    manifest = RunManifest(run_type="landing_batch", run_date="2026-06-04")
    manifest.finish()
    data = manifest.to_dict()
    data["status"] = "failed"

    errors = validate_manifest(data)

    assert "failed manifest must contain at least one failure" in errors


def test_discover_manifest_paths_recurses(tmp_path: Path):
    manifest = RunManifest(run_type="landing_batch", run_date="2026-06-04")
    manifest.finish()
    expected = manifest.write(manifest_path(tmp_path, manifest))
    (tmp_path / "ignore.txt").write_text("not a manifest", encoding="utf-8")

    assert discover_manifest_paths(tmp_path) == [expected]


def test_validate_manifest_rejects_invalid_date_and_naive_timestamps():
    manifest = RunManifest(run_type="landing_batch", run_date="not-a-date")
    manifest.finish()
    data = manifest.to_dict()
    data["started_at"] = "2026-06-04T10:00:00"
    data["finished_at"] = "2026-06-04T10:00:01"

    errors = validate_manifest(data)

    assert "run_date must be an ISO-8601 date" in errors
    assert "started_at and finished_at must include a timezone" in errors
