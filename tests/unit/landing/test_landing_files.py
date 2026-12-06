import json

import pytest

from pipelines.landing.envelope import validate_landing_meta
from pipelines.landing.files import (
    build_file_key,
    delete_prefix,
    endpoint_prefix,
    list_keys,
    mode_prefix,
    put_file,
    put_json,
    read_json,
)


def test_key_layout() -> None:
    assert (
        build_file_key("landing", "sharadar", "stocks", "2026-10-05", "incremental", "page-00000.csv")
        == "landing/sharadar/stocks/dt=2026-10-05/incremental/page-00000.csv"
    )
    assert mode_prefix("landing", "sharadar", "stocks", "2026-10-05", "backfill") == (
        "landing/sharadar/stocks/dt=2026-10-05/backfill/"
    )
    assert endpoint_prefix("landing", "sharadar", "stocks") == "landing/sharadar/stocks/"


def test_local_round_trip_list_read_delete(tmp_path) -> None:
    root = str(tmp_path / "landing-root")
    source_file = tmp_path / "x.csv"
    source_file.write_text("ticker\nZZA\n", encoding="utf-8")
    prefix = mode_prefix("landing", "sharadar", "stocks", "2026-10-05", "incremental")

    put_file("local", root, "bucket", prefix + "page-00000.csv", str(source_file), "text/csv")
    put_json("local", root, "bucket", prefix + "page-00000.meta.json", {"row_count": 1})
    put_json("local", root, "bucket", prefix + "_SUCCESS.json", {"row_count": 1})

    assert list_keys("local", root, "bucket", prefix) == [
        prefix + "_SUCCESS.json",
        prefix + "page-00000.csv",
        prefix + "page-00000.meta.json",
    ]
    assert read_json("local", root, "bucket", prefix + "page-00000.meta.json") == {"row_count": 1}

    assert delete_prefix("local", root, "bucket", prefix) == 3
    assert list_keys("local", root, "bucket", prefix) == []


def test_list_keys_on_a_missing_prefix_is_empty(tmp_path) -> None:
    assert list_keys("local", str(tmp_path), "bucket", "landing/sharadar/nope/") == []


def test_delete_prefix_removes_the_success_marker_first(tmp_path, monkeypatch) -> None:
    root = str(tmp_path)
    prefix = mode_prefix("landing", "sharadar", "stocks", "2026-10-05", "incremental")
    put_json("local", root, "bucket", prefix + "_SUCCESS.json", {})
    put_json("local", root, "bucket", prefix + "page-00000.meta.json", {})
    removed: list[str] = []

    import pipelines.landing.files as files_module

    real_unlink = files_module.Path.unlink

    def recording_unlink(self, *args, **kwargs):
        removed.append(self.name)
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(files_module.Path, "unlink", recording_unlink)
    delete_prefix("local", root, "bucket", prefix)

    assert removed[0] == "_SUCCESS.json"


def test_unsupported_write_target_is_rejected(tmp_path) -> None:
    with pytest.raises(ValueError, match="Unsupported write target"):
        list_keys("s3", str(tmp_path), "bucket", "landing/")


VALID_META = {
    "source": "sharadar", "endpoint": "stocks", "run_date": "2026-10-05", "mode": "incremental",
    "partition_key": "incremental/page-00000", "requested_at": "2026-10-05T01:00:00+00:00",
    "request_url": "https://api.sharadar.com/v1.0/data/stocks?format=csv", "request_params": {"format": "csv"},
    "response_status": 200, "content_sha256": "ab" * 32, "content_bytes": 10, "row_count": 1,
    "header": ["ticker"],
}


def test_validate_landing_meta_accepts_a_complete_meta() -> None:
    validate_landing_meta(dict(VALID_META))


def test_validate_landing_meta_rejects_a_missing_field() -> None:
    meta = dict(VALID_META)
    del meta["row_count"]

    with pytest.raises(ValueError, match="row_count"):
        validate_landing_meta(meta)


def test_validate_landing_meta_rejects_a_payload_key() -> None:
    with pytest.raises(ValueError, match="payload"):
        validate_landing_meta({**VALID_META, "payload": []})
