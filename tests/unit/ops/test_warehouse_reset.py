from datetime import date

import pytest

from pipelines.ops import warehouse_reset as wr


class FakeS3:
    def __init__(self, keys=()):
        self.objects = {k: b"x" for k in keys}

    def list_objects_v2(self, Bucket, Prefix, ContinuationToken=None, MaxKeys=1000):
        keys = sorted(k for k in self.objects if k.startswith(Prefix))
        start = int(ContinuationToken or 0)
        page = keys[start:start + MaxKeys]
        out = {"KeyCount": len(page), "Contents": [{"Key": k} for k in page]}
        if start + MaxKeys < len(keys):
            out["IsTruncated"] = True
            out["NextContinuationToken"] = str(start + MaxKeys)
        else:
            out["IsTruncated"] = False
        return out

    def copy_object(self, Bucket, Key, CopySource):
        self.objects[Key] = self.objects[CopySource["Key"]]

    def delete_object(self, Bucket, Key):
        del self.objects[Key]


class FakeTable:
    def __init__(self, location):
        self._location = location

    def location(self):
        return self._location


class FakeCatalog:
    def __init__(self, tables):
        self.tables = dict(tables)
        self.dropped = []
        self.dropped_ns = []

    def list_tables(self, namespace):
        return [tuple(k.split(".")) for k in self.tables if k.split(".")[0] == namespace]

    def load_table(self, identifier):
        return FakeTable(self.tables[identifier])

    def drop_table(self, identifier):
        self.dropped.append(identifier)

    def drop_namespace(self, namespace):
        self.dropped_ns.append(namespace)


def test_landing_runs_parses_markers():
    keys = [
        "landing/sharadar/daily/dt=2026-10-30/slot=sharadar_1745/incremental/_SUCCESS.json",
        "landing/fmp/x/dt=2026-10-12/rejected_symbols.json",
    ]
    assert wr.landing_runs(keys) == {("sharadar", "daily", date(2026, 10, 30))}


def test_runs_missing_from_landing():
    log_rows = [
        {"source": "sharadar", "endpoint": "daily", "run_date": date(2026, 10, 30)},
        {"source": "sharadar", "endpoint": "daily", "run_date": date(2026, 10, 1)},
    ]
    landing = {("sharadar", "daily", date(2026, 10, 30))}
    assert wr.runs_missing_from_landing(log_rows, landing) == {("sharadar", "daily", date(2026, 10, 1))}


def test_location_scheme_agnostic():
    tables = [
        ("raw.t", "s3a://lakehouse/warehouse/raw.db/t"),
        ("raw.u", "s3://lakehouse/warehouse/raw.db/u-abc"),
    ]
    assert wr.location_violations(tables) == []


def test_location_violation_blocks_all_drops():
    bad = ("curated.t", "s3://lakehouse/warehouse/standardize.db/t")
    assert wr.location_violations([bad]) == ["curated.t -> s3://lakehouse/warehouse/standardize.db/t"]

    catalog = FakeCatalog({
        "curated.t": "s3://lakehouse/warehouse/standardize.db/t",
        "curated.ok": "s3://lakehouse/warehouse/curated.db/ok",
    })
    rc = wr.main(["drop", "--namespaces", "curated", "--execute"], catalog=catalog, s3=FakeS3())
    assert rc == 2
    assert catalog.dropped == []
    assert catalog.dropped_ns == []


def test_drop_execute_drops_tables_then_namespace():
    catalog = FakeCatalog({"raw.a": "s3://lakehouse/warehouse/raw.db/a"})
    assert wr.main(["drop", "--namespaces", "raw", "--execute"], catalog=catalog, s3=FakeS3()) == 0
    assert catalog.dropped == ["raw.a"]
    assert catalog.dropped_ns == ["raw"]


def test_drop_without_execute_changes_nothing():
    catalog = FakeCatalog({"raw.a": "s3://lakehouse/warehouse/raw.db/a"})
    assert wr.main(["drop", "--namespaces", "raw"], catalog=catalog, s3=FakeS3()) == 0
    assert catalog.dropped == []


def test_move_refuses_nonempty_destination():
    s3 = FakeS3(["warehouse/raw.db/a", "warehouse/_old_raw.db/z"])
    with pytest.raises(RuntimeError):
        wr.move_prefix(s3, "lakehouse", "warehouse/raw.db/", "warehouse/_old_raw.db/")
    assert "warehouse/raw.db/a" in s3.objects


def test_move_prefix_moves_all_pages():
    keys = [f"warehouse/raw.db/t/data/{i:05d}.parquet" for i in range(1500)]
    s3 = FakeS3(keys)
    assert wr.move_prefix(s3, "lakehouse", "warehouse/raw.db/", "warehouse/_old_raw.db/") == 1500
    assert not any(k.startswith("warehouse/raw.db/") for k in s3.objects)
    assert sum(k.startswith("warehouse/_old_raw.db/t/data/") for k in s3.objects) == 1500


def test_delete_prefix_only_old():
    s3 = FakeS3(["warehouse/raw.db/a"])
    with pytest.raises(ValueError):
        wr.delete_prefix(s3, "lakehouse", "warehouse/raw.db/")
    assert "warehouse/raw.db/a" in s3.objects


def test_delete_prefix_removes_old():
    s3 = FakeS3(["warehouse/_old_raw.db/a", "warehouse/_old_raw.db/b", "warehouse/curated.db/c"])
    assert wr.delete_prefix(s3, "lakehouse", "warehouse/_old_raw.db/") == 2
    assert list(s3.objects) == ["warehouse/curated.db/c"]


def test_runs_missing_accepts_string_run_date():
    log_rows = [{"source": "fred", "endpoint": "series_observations", "run_date": "2026-10-30"}]
    landing = {("fred", "series_observations", date(2026, 10, 30))}
    assert wr.runs_missing_from_landing(log_rows, landing) == set()


def test_runs_not_in_log():
    log_rows = [{"source": "sharadar", "endpoint": "tickers", "run_date": date(2026, 10, 12)}]
    landing = {("sharadar", "tickers", date(2026, 10, 11)), ("sharadar", "tickers", date(2026, 10, 12))}
    assert wr.runs_not_in_log(log_rows, landing) == {("sharadar", "tickers", date(2026, 10, 11))}
