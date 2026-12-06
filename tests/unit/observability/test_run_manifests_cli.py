from pathlib import Path

from packages.common.run_manifest import RunManifest, manifest_path
from scripts.dev.observability.run_manifests import find_manifest, list_manifests, validate_paths


def write_manifest(root: Path, status: str = "success") -> RunManifest:
    manifest = RunManifest(run_type="landing_batch", run_date="2026-06-04")
    if status == "failed":
        manifest.add_failure(error="expected failure")
    manifest.finish()
    manifest.write(manifest_path(root, manifest))
    return manifest


def test_validate_paths_passes_valid_manifest(tmp_path: Path, capsys):
    manifest = write_manifest(tmp_path)
    path = manifest_path(tmp_path, manifest)

    assert validate_paths([path]) == 0
    assert "Run manifest validation: PASSED" in capsys.readouterr().out


def test_validate_paths_fails_invalid_json(tmp_path: Path, capsys):
    path = tmp_path / "invalid.json"
    path.write_text("not-json", encoding="utf-8")

    assert validate_paths([path]) == 1
    assert "cannot load JSON" in capsys.readouterr().out


def test_list_and_find_manifest(tmp_path: Path, capsys):
    manifest = write_manifest(tmp_path, status="failed")

    assert list_manifests(tmp_path, status="failed", run_type="landing_batch", limit=10) == 0
    assert manifest.run_id in capsys.readouterr().out
    assert find_manifest(tmp_path, manifest.run_id) == manifest_path(tmp_path, manifest)
