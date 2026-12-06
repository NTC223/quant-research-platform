import datetime as dt
from unittest.mock import MagicMock, patch

import polars as pl
import pyarrow.fs as pafs
import pytest

from app.pool.night_cache import NightCache, cache_key


def test_key_changes_with_price_snapshot():
    night_d = dt.date(2026, 10, 20)
    part_key = (True, "sp500", "drop")
    delay = 1
    registry_version = "0.25.0"
    node_id = "node_abc123"
    window = 252
    dim_date_snapshot = 999

    k1 = cache_key(
        night_d=night_d,
        partition_key=part_key,
        delay=delay,
        registry_version=registry_version,
        node_id=node_id,
        window=window,
        fam_snapshots={"price": 1001, "universe": 2001},
        dim_date_snapshot=dim_date_snapshot,
    )
    k2 = cache_key(
        night_d=night_d,
        partition_key=part_key,
        delay=delay,
        registry_version=registry_version,
        node_id=node_id,
        window=window,
        fam_snapshots={"price": 1002, "universe": 2001},
        dim_date_snapshot=dim_date_snapshot,
    )

    assert isinstance(k1, str) and len(k1) == 64
    assert isinstance(k2, str) and len(k2) == 64
    assert k1 != k2


def test_key_stable_for_same_inputs():
    night_d = dt.date(2026, 10, 20)
    part_key = (True, "sp500", "drop")

    k1 = cache_key(
        night_d=night_d,
        partition_key=part_key,
        delay=1,
        registry_version="0.25.0",
        node_id="node_abc123",
        window=252,
        fam_snapshots={"price": 1001, "universe": 2001},
        dim_date_snapshot=500,
    )
    k2 = cache_key(
        night_d=night_d,
        partition_key=part_key,
        delay=1,
        registry_version="0.25.0",
        node_id="node_abc123",
        window=252,
        fam_snapshots={"universe": 2001, "price": 1001},
        dim_date_snapshot=500,
    )

    assert k1 == k2


def test_corrupt_object_is_miss(tmp_path):
    fs = pafs.LocalFileSystem()
    night_d = dt.date(2026, 10, 20)
    prefix = str(tmp_path / "cache")
    cache = NightCache(fs=fs, prefix=prefix, night_d=night_d)

    key = "corrupt_node_key"
    path = cache._path(key)
    parent = path.rsplit("/", 1)[0]
    fs.create_dir(parent, recursive=True)
    with fs.open_output_stream(path) as stream:
        stream.write(b"this is corrupt non-parquet data")

    result = cache.get(key)
    assert result is None


def test_drop_night(tmp_path):
    fs = pafs.LocalFileSystem()
    night_d = dt.date(2026, 10, 20)
    prefix = str(tmp_path / "lakehouse" / "pool-night-cache" / str(night_d))
    cache = NightCache(fs=fs, prefix=prefix, night_d=night_d)

    series = pl.Series("val", [1.0, 2.0, 3.0])
    cache.put("node_1", series)
    assert cache.exists("node_1") is True
    assert cache.get("node_1") is not None

    cache.drop_night()
    assert cache.exists("node_1") is False
    assert cache.get("node_1") is None


def test_two_instances_share_objects(tmp_path):
    fs = pafs.LocalFileSystem()
    night_d = dt.date(2026, 10, 20)
    prefix = str(tmp_path / "lakehouse" / "pool-night-cache" / str(night_d))

    runner1 = NightCache(fs=fs, prefix=prefix, night_d=night_d)
    runner2 = NightCache(fs=fs, prefix=prefix, night_d=night_d)

    s1 = pl.Series("node_rank", [0.1, 0.5, 0.9, None])
    runner1.put("node_rank_key", s1)

    assert runner2.exists("node_rank_key") is True
    s2 = runner2.get("node_rank_key")
    assert s2 is not None
    assert s2.equals(s1, null_equal=True)


def test_missing_key_returns_none(tmp_path):
    fs = pafs.LocalFileSystem()
    cache = NightCache(fs=fs, prefix=str(tmp_path / "cache"), night_d=dt.date(2026, 10, 20))
    assert cache.exists("missing") is False
    assert cache.get("missing") is None


def test_evict_removes_keys(tmp_path):
    fs = pafs.LocalFileSystem()
    cache = NightCache(fs=fs, prefix=str(tmp_path / "cache"), night_d=dt.date(2026, 10, 20))

    s1 = pl.Series("k1", [1.0])
    s2 = pl.Series("k2", [2.0])
    cache.put("key1", s1)
    cache.put("key2", s2)

    assert cache.exists("key1") is True
    assert cache.exists("key2") is True

    cache.evict(["key1", "key2"])
    assert cache.exists("key1") is False
    assert cache.exists("key2") is False


def test_dataframe_roundtrip_and_miss(tmp_path):
    fs = pafs.LocalFileSystem()
    cache = NightCache(fs=fs, prefix=str(tmp_path / "cache"), night_d=dt.date(2026, 10, 20))

    df = pl.DataFrame({"a": [1, 2], "b": [3.0, 4.0]})
    cache.put("draft/1/100", df)

    assert cache.exists("draft/1/100") is True
    loaded = cache.get_frame("draft/1/100")
    assert loaded is not None
    assert loaded.equals(df)

    assert cache.get_frame("nonexistent") is None


def test_from_env_constructs_s3_filesystem(monkeypatch):
    monkeypatch.setenv("PYICEBERG_CATALOG__DEFAULT__S3__ENDPOINT", "http://minio-test:9000")
    monkeypatch.setenv("PYICEBERG_CATALOG__DEFAULT__S3__ACCESS_KEY_ID", "testuser")
    monkeypatch.setenv("PYICEBERG_CATALOG__DEFAULT__S3__SECRET_ACCESS_KEY", "testpass")

    fake_s3 = MagicMock()
    with patch("pyarrow.fs.S3FileSystem", return_value=fake_s3) as mock_s3_cls:
        night_d = dt.date(2026, 10, 20)
        cache = NightCache.from_env(night_d)
        mock_s3_cls.assert_called_once_with(
            access_key="testuser",
            secret_key="testpass",
            endpoint_override="minio-test:9000",
            scheme="http",
        )
        assert cache.fs is fake_s3
        assert cache.prefix == "lakehouse/pool-night-cache/2026-10-20"
        assert cache.night_d == night_d


def test_key_changes_with_pipeline_version(monkeypatch):
    import app.pool.night_cache as nc_mod

    night_d = dt.date(2026, 10, 20)
    part_key = (True, "sp500", "drop")
    delay = 1
    registry_version = "0.25.0"
    node_id = "node_abc123"
    window = 252
    dim_date_snapshot = 999
    fam_snaps = {"price": 1001, "universe": 2001}

    k1 = cache_key(
        night_d=night_d,
        partition_key=part_key,
        delay=delay,
        registry_version=registry_version,
        node_id=node_id,
        window=window,
        fam_snapshots=fam_snaps,
        dim_date_snapshot=dim_date_snapshot,
    )

    monkeypatch.setattr(nc_mod, "POOL_PIPELINE_VERSION", "999")
    k2 = cache_key(
        night_d=night_d,
        partition_key=part_key,
        delay=delay,
        registry_version=registry_version,
        node_id=node_id,
        window=window,
        fam_snapshots=fam_snaps,
        dim_date_snapshot=dim_date_snapshot,
    )

    assert isinstance(k1, str) and len(k1) == 64
    assert isinstance(k2, str) and len(k2) == 64
    assert k1 != k2


def test_cache_miss_on_pipeline_version_change(tmp_path, monkeypatch):
    import app.pool.night_cache as nc_mod

    fs = pafs.LocalFileSystem()
    night_d = dt.date(2026, 10, 20)
    prefix = str(tmp_path / "cache")
    cache = NightCache(fs=fs, prefix=prefix, night_d=night_d)

    inputs = dict(
        night_d=night_d,
        partition_key=(True, "sp500", "drop"),
        delay=1,
        registry_version="0.25.0",
        node_id="node_version_test",
        window=252,
        fam_snapshots={"price": 1001},
        dim_date_snapshot=500,
    )

    monkeypatch.setattr(nc_mod, "POOL_PIPELINE_VERSION", "1")
    k1 = cache_key(**inputs)
    s = pl.Series("val", [10.0, 20.0])
    cache.put(k1, s)

    assert cache.exists(k1) is True
    assert cache.get(k1) is not None

    monkeypatch.setattr(nc_mod, "POOL_PIPELINE_VERSION", "2")
    k2 = cache_key(**inputs)

    assert k1 != k2
    assert cache.exists(k2) is False
    assert cache.get(k2) is None


def test_night_cache_drop_night_class_method(monkeypatch):
    mock_instance = MagicMock()
    with patch.object(NightCache, "from_env", return_value=mock_instance) as mock_from_env:
        session_d = dt.date(2026, 10, 20)
        NightCache.drop_night(session_d)
        mock_from_env.assert_called_once_with(session_d)
        mock_instance.drop_night.assert_called_once()

    failing_instance = MagicMock()
    failing_instance.drop_night.side_effect = RuntimeError("MinIO unavailable")
    with patch.object(NightCache, "from_env", return_value=failing_instance):
        NightCache.drop_night(dt.date(2026, 10, 20))


def test_cache_key_changes_with_tail_rows():
    night_d = dt.date(2026, 10, 20)
    part_key = (True, "sp500", "drop")
    delay = 1
    registry_version = "0.25.0"
    node_id = "node_abc123"
    window = 252
    dim_date_snapshot = 500
    fam_snapshots = {"price": 1001, "universe": 2001}

    k_none = cache_key(
        night_d=night_d,
        partition_key=part_key,
        delay=delay,
        registry_version=registry_version,
        node_id=node_id,
        window=window,
        fam_snapshots=fam_snapshots,
        dim_date_snapshot=dim_date_snapshot,
    )
    k_explicit_none = cache_key(
        night_d=night_d,
        partition_key=part_key,
        delay=delay,
        registry_version=registry_version,
        node_id=node_id,
        window=window,
        fam_snapshots=fam_snapshots,
        dim_date_snapshot=dim_date_snapshot,
        tail_rows=None,
    )
    k_3 = cache_key(
        night_d=night_d,
        partition_key=part_key,
        delay=delay,
        registry_version=registry_version,
        node_id=node_id,
        window=window,
        fam_snapshots=fam_snapshots,
        dim_date_snapshot=dim_date_snapshot,
        tail_rows=3,
    )
    k_12 = cache_key(
        night_d=night_d,
        partition_key=part_key,
        delay=delay,
        registry_version=registry_version,
        node_id=node_id,
        window=window,
        fam_snapshots=fam_snapshots,
        dim_date_snapshot=dim_date_snapshot,
        tail_rows=12,
    )

    assert k_none == k_explicit_none
    assert k_3 != k_12
    assert k_3 != k_none
    assert k_12 != k_none


def _grid(dates, secs):
    return pl.DataFrame({"date": [d for d in dates for _ in secs], "security_id": [s for _ in dates for s in secs]})


def test_grid_fingerprint_separates_grids_with_the_same_row_count():
    from app.pool.night_cache import grid_fingerprint

    d = [dt.date(2026, 11, i) for i in range(1, 7)]
    a = _grid(d[:4], ["A", "B", "C"])
    b = _grid(d[:3], ["A", "B", "C", "D"])
    c = _grid(d[2:6], ["A", "B", "C"])
    assert a.height == b.height == c.height
    assert len({grid_fingerprint(a), grid_fingerprint(b), grid_fingerprint(c)}) == 3
    assert grid_fingerprint(a) == grid_fingerprint(_grid(d[:4], ["A", "B", "C"]))


def test_get_rejects_a_column_written_for_another_grid(tmp_path):
    from app.pool.night_cache import grid_fingerprint

    cache = NightCache(fs=pafs.LocalFileSystem(), prefix=str(tmp_path / "c"), night_d=dt.date(2026, 11, 5))
    d = [dt.date(2026, 11, i) for i in range(1, 5)]
    g1, g2 = _grid(d[:4], ["A", "B", "C"]), _grid(d[:3], ["A", "B", "C", "D"])
    col = pl.Series("n1", range(12), dtype=pl.Float64)

    cache.put("k", col, grid_fp=grid_fingerprint(g1))
    assert cache.get("k", grid_fp=grid_fingerprint(g1)).to_list() == col.to_list()
    assert cache.get("k", grid_fp=grid_fingerprint(g2)) is None
    cache.put("old", col)
    assert cache.get("old", grid_fp=grid_fingerprint(g1)) is None
    assert cache.get("old") is not None
