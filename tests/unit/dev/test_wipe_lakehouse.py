from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
from typing import Any
import pytest
import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[3]
SCRIPT_PATH = ROOT / "scripts" / "dev" / "wipe_lakehouse.py"
_FAMILY_MARTS = [
    "curated_fields_price_daily",
    "curated_fields_vwap_daily",
    "curated_fields_fundamental_daily",
    "curated_fields_group_daily",
    "curated_fields_ratios_daily",
]
_REQUIRED_TBL2 = f"curated.{_FAMILY_MARTS[0]}"
_REQUIRED_TBL2_SHORT = _FAMILY_MARTS[0]
_BASE_TABLES = {f"curated.{t}": 10 for t in _FAMILY_MARTS}
_BASE_SHORTS = list(_FAMILY_MARTS)


def _load_module():
    spec = importlib.util.spec_from_file_location("wipe_lakehouse", SCRIPT_PATH)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class FakeTable:
    def __init__(self, identifier: str | tuple[str, ...], location: str, total_records: int = 100):
        self.identifier = tuple(identifier.split(".")) if isinstance(identifier, str) else identifier
        self._location = location
        self._total_records = total_records
        self.metadata = type("Metadata", (), {"location": location})()

    def location(self) -> str:
        return self._location

    def current_snapshot(self):
        return type("Snapshot", (), {"summary": {"total-records": str(self._total_records)}})()


class FakeCatalog:
    def __init__(
        self,
        namespaces: dict[str, list[str]] | None = None,
        table_locations: dict[str, str] | None = None,
        table_records: dict[str, int] | None = None,
    ):
        self._namespaces = namespaces or {}
        self._table_locations = table_locations or {}
        self._table_records = table_records or {}
        self.dropped_tables: list[str | tuple[str, ...]] = []
        self.dropped_namespaces: list[str | tuple[str, ...]] = []

    def list_namespaces(self):
        return [(ns,) for ns in self._namespaces.keys()]

    def list_tables(self, namespace: str | tuple[str, ...]):
        ns_str = namespace[0] if isinstance(namespace, tuple) else namespace
        return [(ns_str, t) for t in self._namespaces.get(ns_str, [])]

    def load_table(self, identifier: str | tuple[str, ...]):
        if isinstance(identifier, tuple):
            full_name = ".".join(identifier)
        else:
            full_name = str(identifier)
        loc = self._table_locations.get(
            full_name, f"s3a://lakehouse/warehouse/{full_name.replace('.', '/')}"
        )
        records = self._table_records.get(full_name, 100)
        return FakeTable(identifier, loc, records)

    def drop_table(self, identifier: str | tuple[str, ...]):
        self.dropped_tables.append(identifier)

    def drop_namespace(self, namespace: str | tuple[str, ...]):
        ns_str = namespace[0] if isinstance(namespace, tuple) else namespace
        self.dropped_namespaces.append(ns_str)


class FakeS3Client:
    def __init__(self, objects: list[dict[str, Any]]):
        self.objects = objects

    def get_paginator(self, operation_name: str):
        assert operation_name == "list_objects_v2"
        return FakePaginator(self.objects)


class FakePaginator:
    def __init__(self, contents: list[dict[str, Any]]):
        self.contents = contents

    def paginate(self, Bucket: str, Prefix: str):
        filtered = [o for o in self.contents if o["Key"].startswith(Prefix)]
        yield {"Contents": filtered}


def _create_parquet(path: Path, num_rows: int):
    path.parent.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_arrays([pa.array(range(num_rows))], names=["id"])
    pq.write_table(table, path)


def _setup_valid_baseline(baseline_dir: Path, tables: dict[str, int]) -> Path:
    baseline_dir.mkdir(parents=True, exist_ok=True)
    inventory = {
        "tables": {
            tbl: {
                "location": f"s3a://lakehouse/warehouse/{tbl.replace('.', '/')}",
                "total-records": count,
                "summary": {"total-records": str(count)},
            }
            for tbl, count in tables.items()
        },
        "bucket_sizes": {"landing": "10 MB", "warehouse": "20 MB"},
    }
    with (baseline_dir / "inventory.json").open("w", encoding="utf-8") as f:
        json.dump(inventory, f)

    for tbl, count in tables.items():
        short_name = tbl.split(".")[-1]
        _create_parquet(baseline_dir / short_name / "year=2026" / "part.parquet", count)

    return baseline_dir


def _setup_landing_backup(backup_dir: Path, objects: list[dict[str, Any]]) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    for obj in objects:
        key = obj["Key"]
        rel_key = key.removeprefix("landing/").lstrip("/")
        p = backup_dir / rel_key
        p.parent.mkdir(parents=True, exist_ok=True)
        size = obj.get("Size", 10)
        p.write_bytes(b"x" * size)
    return backup_dir


def test_plan_construction(tmp_path: Path):
    mod = _load_module()

    catalog = FakeCatalog(
        namespaces={
            "raw": ["raw_sharadar_sep", "raw_load_log"],
            "standardize": ["std_cm_trading_day"],
            "curated": _BASE_SHORTS,
            "default": ["some_external_tbl"],
        },
        table_locations={
            "default.some_external_tbl": "s3a://lakehouse/external/default/t1"
        },
        table_records={f"curated.{t}": 60 for t in _FAMILY_MARTS},
    )

    s3_objects = [
        {"Key": "landing/sharadar/sep/p1.csv", "Size": 100},
        {"Key": "landing/sharadar/sep/_SUCCESS.json", "Size": 20},
    ]
    s3_client = FakeS3Client(s3_objects)

    baseline_dir = _setup_valid_baseline(
        tmp_path / "baseline",
        {f"curated.{t}": 60 for t in _FAMILY_MARTS},
    )
    backup_dir = _setup_landing_backup(tmp_path / "landing_backup", s3_objects)

    plan, token = mod.generate_plan_and_token(
        catalog=catalog,
        s3_client=s3_client,
        baseline_dir=baseline_dir,
        landing_backup_dir=backup_dir,
        bucket="lakehouse",
    )

    assert "default" not in plan["namespaces_to_drop"]
    assert set(plan["namespaces_to_drop"]) == {"raw", "standardize", "curated"}

    assert "default.some_external_tbl" not in plan["tables_to_drop"]
    assert "raw.raw_sharadar_sep" in plan["tables_to_drop"]
    assert "raw.raw_load_log" in plan["tables_to_drop"]
    assert "standardize.std_cm_trading_day" in plan["tables_to_drop"]
    assert "curated.curated_fields_price_daily" in plan["tables_to_drop"]

    assert plan["minio_prefixes_to_delete"] == ["landing/", "warehouse/"]

    assert isinstance(token, str)
    assert len(token) == 64


def test_refuse_if_missing_inventory(tmp_path: Path):
    mod = _load_module()

    catalog = FakeCatalog(namespaces={"raw": ["t1"]})
    s3_client = FakeS3Client([])
    empty_baseline = tmp_path / "baseline_no_inventory"
    empty_baseline.mkdir(parents=True)
    backup_dir = tmp_path / "backup"
    backup_dir.mkdir(parents=True)

    with pytest.raises(Exception, match="inventory"):
        mod.generate_plan_and_token(
            catalog=catalog,
            s3_client=s3_client,
            baseline_dir=empty_baseline,
            landing_backup_dir=backup_dir,
            bucket="lakehouse",
        )


def test_refuse_if_missing_landing_backup(tmp_path: Path):
    mod = _load_module()

    catalog = FakeCatalog(
        namespaces={"raw": ["t1"], "curated": _BASE_SHORTS},
        table_records=dict(_BASE_TABLES),
    )
    s3_objects = [{"Key": "landing/file.csv", "Size": 50}]
    s3_client = FakeS3Client(s3_objects)

    baseline_dir = _setup_valid_baseline(
        tmp_path / "baseline",
        dict(_BASE_TABLES),
    )
    non_existent_backup = tmp_path / "no_backup"

    with pytest.raises(Exception, match="landing"):
        mod.generate_plan_and_token(
            catalog=catalog,
            s3_client=s3_client,
            baseline_dir=non_existent_backup,
            landing_backup_dir=non_existent_backup,
            bucket="lakehouse",
        )


def test_refuse_if_landing_backup_object_count_mismatch(tmp_path: Path):
    mod = _load_module()

    catalog = FakeCatalog(
        namespaces={"raw": ["t1"], "curated": _BASE_SHORTS},
        table_records=dict(_BASE_TABLES),
    )
    s3_objects = [
        {"Key": "landing/f1.csv", "Size": 50},
        {"Key": "landing/f2.csv", "Size": 50},
    ]
    s3_client = FakeS3Client(s3_objects)

    baseline_dir = _setup_valid_baseline(
        tmp_path / "baseline",
        dict(_BASE_TABLES),
    )
    backup_dir = _setup_landing_backup(tmp_path / "backup", s3_objects[:1])

    with pytest.raises(Exception, match="số object|lệch"):
        mod.generate_plan_and_token(
            catalog=catalog,
            s3_client=s3_client,
            baseline_dir=baseline_dir,
            landing_backup_dir=backup_dir,
            bucket="lakehouse",
        )


def test_refuse_if_landing_backup_total_bytes_mismatch(tmp_path: Path):
    mod = _load_module()

    catalog = FakeCatalog(
        namespaces={"raw": ["t1"], "curated": _BASE_SHORTS},
        table_records=dict(_BASE_TABLES),
    )
    s3_objects = [{"Key": "landing/f1.csv", "Size": 100}]
    s3_client = FakeS3Client(s3_objects)

    baseline_dir = _setup_valid_baseline(
        tmp_path / "baseline",
        dict(_BASE_TABLES),
    )
    backup_dir = _setup_landing_backup(tmp_path / "backup", [{"Key": "landing/f1.csv", "Size": 50}])

    with pytest.raises(Exception, match="tổng byte|lệch"):
        mod.generate_plan_and_token(
            catalog=catalog,
            s3_client=s3_client,
            baseline_dir=baseline_dir,
            landing_backup_dir=backup_dir,
            bucket="lakehouse",
        )


def test_refuse_if_parquet_rows_mismatch(tmp_path: Path):
    mod = _load_module()

    catalog = FakeCatalog(
        namespaces={"curated": _BASE_SHORTS},
        table_records={f"curated.{t}": 100 for t in _FAMILY_MARTS},
    )
    s3_client = FakeS3Client([])
    backup_dir = _setup_landing_backup(tmp_path / "backup", [])

    baseline_dir = _setup_valid_baseline(
        tmp_path / "baseline",
        {f"curated.{t}": 100 for t in _FAMILY_MARTS},
    )
    _create_parquet(baseline_dir / _FAMILY_MARTS[0] / "year=2026" / "part.parquet", 80)

    with pytest.raises(Exception, match="dòng|lệch"):
        mod.generate_plan_and_token(
            catalog=catalog,
            s3_client=s3_client,
            baseline_dir=baseline_dir,
            landing_backup_dir=backup_dir,
            bucket="lakehouse",
        )


def test_refuse_if_default_table_points_to_wipe_prefix(tmp_path: Path):
    mod = _load_module()

    catalog = FakeCatalog(
        namespaces={
            "raw": ["t1"],
            "curated": _BASE_SHORTS,
            "default": ["bad_table"],
        },
        table_locations={
            "default.bad_table": "s3a://lakehouse/warehouse/default/bad_table"
        },
        table_records=dict(_BASE_TABLES),
    )
    s3_client = FakeS3Client([])
    baseline_dir = _setup_valid_baseline(
        tmp_path / "baseline",
        dict(_BASE_TABLES),
    )
    backup_dir = _setup_landing_backup(tmp_path / "backup", [])

    with pytest.raises(Exception, match="default"):
        mod.generate_plan_and_token(
            catalog=catalog,
            s3_client=s3_client,
            baseline_dir=baseline_dir,
            landing_backup_dir=backup_dir,
            bucket="lakehouse",
        )


def test_token_changes_when_plan_changes(tmp_path: Path):
    mod = _load_module()

    catalog1 = FakeCatalog(
        namespaces={"raw": ["t1"], "curated": _BASE_SHORTS},
        table_records=dict(_BASE_TABLES),
    )
    catalog2 = FakeCatalog(
        namespaces={"raw": ["t1", "t2"], "curated": _BASE_SHORTS},
        table_records=dict(_BASE_TABLES),
    )
    s3_client = FakeS3Client([])
    baseline_dir = _setup_valid_baseline(
        tmp_path / "baseline",
        dict(_BASE_TABLES),
    )
    backup_dir = _setup_landing_backup(tmp_path / "backup", [])

    _, token1 = mod.generate_plan_and_token(
        catalog=catalog1,
        s3_client=s3_client,
        baseline_dir=baseline_dir,
        landing_backup_dir=backup_dir,
        bucket="lakehouse",
    )
    _, token2 = mod.generate_plan_and_token(
        catalog=catalog2,
        s3_client=s3_client,
        baseline_dir=baseline_dir,
        landing_backup_dir=backup_dir,
        bucket="lakehouse",
    )

    assert token1 != token2


def test_execute_fails_on_wrong_token_without_deleting(tmp_path: Path):
    mod = _load_module()

    catalog = FakeCatalog(
        namespaces={"raw": ["t1"], "curated": _BASE_SHORTS},
        table_records=dict(_BASE_TABLES),
    )
    s3_client = FakeS3Client([])
    baseline_dir = _setup_valid_baseline(
        tmp_path / "baseline",
        dict(_BASE_TABLES),
    )
    backup_dir = _setup_landing_backup(tmp_path / "backup", [])

    plan, token = mod.generate_plan_and_token(
        catalog=catalog,
        s3_client=s3_client,
        baseline_dir=baseline_dir,
        landing_backup_dir=backup_dir,
        bucket="lakehouse",
    )

    executed_cmds = []

    def mock_rm_runner(cmd):
        executed_cmds.append(cmd)

    with pytest.raises(Exception, match="Token"):
        mod.execute_wipe(
            plan=plan,
            token=token,
            confirm_token="wrong_token_12345",
            catalog=catalog,
            rm_runner=mock_rm_runner,
        )

    assert len(catalog.dropped_tables) == 0
    assert len(catalog.dropped_namespaces) == 0
    assert len(executed_cmds) == 0


def test_execute_succeeds_on_correct_token(tmp_path: Path):
    mod = _load_module()

    catalog = FakeCatalog(
        namespaces={
            "raw": ["raw_t1"],
            "curated": _BASE_SHORTS,
        },
        table_records=dict(_BASE_TABLES),
    )
    s3_client = FakeS3Client([])
    baseline_dir = _setup_valid_baseline(
        tmp_path / "baseline",
        dict(_BASE_TABLES),
    )
    backup_dir = _setup_landing_backup(tmp_path / "backup", [])

    plan, token = mod.generate_plan_and_token(
        catalog=catalog,
        s3_client=s3_client,
        baseline_dir=baseline_dir,
        landing_backup_dir=backup_dir,
        bucket="lakehouse",
    )

    executed_cmds = []

    def mock_rm_runner(cmd):
        executed_cmds.append(cmd)

    mod.execute_wipe(
        plan=plan,
        token=token,
        confirm_token=token,
        catalog=catalog,
        rm_runner=mock_rm_runner,
    )

    assert "raw.raw_t1" in catalog.dropped_tables
    assert f"curated.{_FAMILY_MARTS[0]}" in catalog.dropped_tables

    assert "raw" in catalog.dropped_namespaces
    assert "curated" in catalog.dropped_namespaces

    expected_prefixes = {"local/lakehouse/landing/", "local/lakehouse/warehouse/"}
    actual_targets = {cmd[-1] for cmd in executed_cmds}
    assert actual_targets == expected_prefixes
    for cmd in executed_cmds:
        assert cmd[:6] == ["docker", "exec", "minio", "mc", "rm", "--recursive"]


def test_main_cli_help():
    mod = _load_module()
    with pytest.raises(SystemExit) as exc:
        mod.main(["--help"])
    assert exc.value.code == 0


def test_main_cli_plan(tmp_path: Path, monkeypatch, capsys):
    mod = _load_module()

    catalog = FakeCatalog(
        namespaces={"raw": ["t1"], "curated": _BASE_SHORTS},
        table_records=dict(_BASE_TABLES),
    )
    s3_client = FakeS3Client([])
    baseline_dir = _setup_valid_baseline(
        tmp_path / "baseline",
        dict(_BASE_TABLES),
    )
    backup_dir = _setup_landing_backup(tmp_path / "backup", [])

    monkeypatch.setattr("pyiceberg.catalog.load_catalog", lambda name: catalog)
    monkeypatch.setattr("pipelines.landing.object_store.make_s3_client", lambda: s3_client)

    mod.main([
        "--plan",
        "--baseline", str(baseline_dir),
        "--landing-backup", str(backup_dir),
        "--bucket", "lakehouse",
    ])

    captured = capsys.readouterr()
    assert "Kế hoạch xoá Lakehouse" in captured.out
    assert "Token kế hoạch:" in captured.out


def test_refuse_if_inventory_missing_required_table(tmp_path: Path):
    mod = _load_module()

    catalog = FakeCatalog(
        namespaces={"curated": _BASE_SHORTS},
    )
    s3_client = FakeS3Client([])
    backup_dir = _setup_landing_backup(tmp_path / "backup", [])

    baseline_dir = _setup_valid_baseline(
        tmp_path / "baseline",
        {f"curated.{_FAMILY_MARTS[0]}": 10},
    )
    _create_parquet(baseline_dir / _FAMILY_MARTS[1] / "year=2026" / "part.parquet", 10)

    with pytest.raises(ValueError, match="inventory.*thiếu|không tìm thấy|total-records"):
        mod.generate_plan_and_token(
            catalog=catalog,
            s3_client=s3_client,
            baseline_dir=baseline_dir,
            landing_backup_dir=backup_dir,
            bucket="lakehouse",
        )


def test_refuse_if_inventory_total_records_is_none(tmp_path: Path):
    mod = _load_module()

    catalog = FakeCatalog(
        namespaces={"curated": _BASE_SHORTS},
    )
    s3_client = FakeS3Client([])
    backup_dir = _setup_landing_backup(tmp_path / "backup", [])

    baseline_dir = tmp_path / "baseline"
    baseline_dir.mkdir(parents=True, exist_ok=True)
    inventory = {
        "tables": {
            f"curated.{t}": {
                "location": f"s3a://lakehouse/warehouse/curated/{t}",
                "total-records": 10 if t != _FAMILY_MARTS[0] else None,
                "summary": {"total-records": "10"} if t != _FAMILY_MARTS[0] else {},
            }
            for t in _FAMILY_MARTS
        }
    }
    with (baseline_dir / "inventory.json").open("w", encoding="utf-8") as f:
        json.dump(inventory, f)

    for t in _FAMILY_MARTS:
        _create_parquet(baseline_dir / t / "year=2026" / "part.parquet", 10)

    with pytest.raises(ValueError, match="total-records|thiếu"):
        mod.generate_plan_and_token(
            catalog=catalog,
            s3_client=s3_client,
            baseline_dir=baseline_dir,
            landing_backup_dir=backup_dir,
            bucket="lakehouse",
        )


def test_refuse_if_default_table_location_without_trailing_slash(tmp_path: Path):
    mod = _load_module()

    catalog = FakeCatalog(
        namespaces={
            "raw": ["t1"],
            "curated": _BASE_SHORTS,
            "default": ["bad_table_no_slash"],
        },
        table_locations={
            "default.bad_table_no_slash": "s3a://lakehouse/warehouse"
        },
        table_records=dict(_BASE_TABLES),
    )
    s3_client = FakeS3Client([])
    baseline_dir = _setup_valid_baseline(
        tmp_path / "baseline",
        dict(_BASE_TABLES),
    )
    backup_dir = _setup_landing_backup(tmp_path / "backup", [])

    with pytest.raises(ValueError, match="default"):
        mod.generate_plan_and_token(
            catalog=catalog,
            s3_client=s3_client,
            baseline_dir=baseline_dir,
            landing_backup_dir=backup_dir,
            bucket="lakehouse",
        )


def test_execute_fails_if_prefix_not_in_whitelist():
    mod = _load_module()

    catalog = FakeCatalog()
    plan = {
        "bucket": "lakehouse",
        "tables_to_drop": [],
        "namespaces_to_drop": [],
        "minio_prefixes_to_delete": ["landing/", "other/"],
    }
    token = mod.compute_token(plan)

    with pytest.raises(ValueError, match="whitelist"):
        mod.execute_wipe(
            plan=plan,
            token=token,
            confirm_token=token,
            catalog=catalog,
            rm_runner=lambda cmd: None,
        )

    plan_no_slash = {
        "bucket": "lakehouse",
        "tables_to_drop": [],
        "namespaces_to_drop": [],
        "minio_prefixes_to_delete": ["landing"],
    }
    token_no_slash = mod.compute_token(plan_no_slash)

    with pytest.raises(ValueError, match="whitelist"):
        mod.execute_wipe(
            plan=plan_no_slash,
            token=token_no_slash,
            confirm_token=token_no_slash,
            catalog=catalog,
            rm_runner=lambda cmd: None,
        )


def test_execute_fails_if_bucket_empty():
    mod = _load_module()

    catalog = FakeCatalog()
    plan = {
        "bucket": "",
        "tables_to_drop": [],
        "namespaces_to_drop": [],
        "minio_prefixes_to_delete": ["landing/"],
    }
    token = mod.compute_token(plan)

    with pytest.raises(ValueError, match="[Bb]ucket"):
        mod.execute_wipe(
            plan=plan,
            token=token,
            confirm_token=token,
            catalog=catalog,
            rm_runner=lambda cmd: None,
        )


def test_expected_rows_source_is_only_inventory(tmp_path: Path):
    mod = _load_module()

    catalog = FakeCatalog(
        namespaces={"curated": _BASE_SHORTS},
        table_records={f"curated.{t}": 9999 for t in _FAMILY_MARTS},
    )
    s3_client = FakeS3Client([])
    baseline_dir = _setup_valid_baseline(
        tmp_path / "baseline",
        dict(_BASE_TABLES),
    )
    backup_dir = _setup_landing_backup(tmp_path / "backup", [])

    plan, token = mod.generate_plan_and_token(
        catalog=catalog,
        s3_client=s3_client,
        baseline_dir=baseline_dir,
        landing_backup_dir=backup_dir,
        bucket="lakehouse",
    )
    assert len(token) == 64


def test_inventory_matches_exact_fullname_when_cur_probe_comes_first(tmp_path: Path):
    mod = _load_module()

    catalog = FakeCatalog(
        namespaces={"curated": _BASE_SHORTS},
        table_records={f"curated.{t}": 50 for t in _FAMILY_MARTS},
    )
    s3_client = FakeS3Client([])
    backup_dir = _setup_landing_backup(tmp_path / "backup", [])

    baseline_dir = tmp_path / "baseline"
    baseline_dir.mkdir(parents=True, exist_ok=True)
    probe_tbl = _FAMILY_MARTS[0]
    inventory = {
        "tables": {
            f"cur_probe.{probe_tbl}": {
                "location": f"s3a://lakehouse/warehouse/cur_probe/{probe_tbl}",
                "total-records": 0,
                "summary": {"total-records": "0"},
            },
            **{
                f"curated.{t}": {
                    "location": f"s3a://lakehouse/warehouse/curated/{t}",
                    "total-records": 50,
                    "summary": {"total-records": "50"},
                }
                for t in _FAMILY_MARTS
            },
        }
    }
    with (baseline_dir / "inventory.json").open("w", encoding="utf-8") as f:
        json.dump(inventory, f)

    for t in _FAMILY_MARTS:
        _create_parquet(baseline_dir / t / "year=2026" / "part.parquet", 50)

    extracted_rows = mod._extract_expected_records_from_inventory(inventory, f"curated.{probe_tbl}")
    assert extracted_rows == 50

    plan, token = mod.generate_plan_and_token(
        catalog=catalog,
        s3_client=s3_client,
        baseline_dir=baseline_dir,
        landing_backup_dir=backup_dir,
        bucket="lakehouse",
    )
    assert len(token) == 64
    assert f"curated.{probe_tbl}" in plan["tables_to_drop"]


def test_refuse_if_inventory_only_has_probe_table_and_no_curated_table(tmp_path: Path):
    mod = _load_module()

    catalog = FakeCatalog(
        namespaces={"curated": _BASE_SHORTS},
        table_records={f"curated.{t}": 50 for t in _FAMILY_MARTS},
    )
    s3_client = FakeS3Client([])
    backup_dir = _setup_landing_backup(tmp_path / "backup", [])

    baseline_dir = tmp_path / "baseline"
    baseline_dir.mkdir(parents=True, exist_ok=True)
    second_table = mod.BASELINE_REQUIRED_TABLES[1]
    second_short = second_table.split(".")[-1]
    probe_table = f"cur_probe.{second_short}"

    inventory = {
        "tables": {
            probe_table: {
                "location": f"s3a://lakehouse/warehouse/cur_probe/{second_short}",
                "total-records": 100,
                "summary": {"total-records": "100"},
            },
            **{
                f"curated.{t}": {
                    "location": f"s3a://lakehouse/warehouse/curated/{t}",
                    "total-records": 50,
                    "summary": {"total-records": "50"},
                }
                for t in _FAMILY_MARTS if t != second_short
            },
        }
    }
    with (baseline_dir / "inventory.json").open("w", encoding="utf-8") as f:
        json.dump(inventory, f)

    for t in _FAMILY_MARTS:
        _create_parquet(baseline_dir / t / "year=2026" / "part.parquet", 50)

    assert mod._extract_expected_records_from_inventory(inventory, f"curated.{second_table}") is None

    with pytest.raises(ValueError, match="inventory.*thiếu|không tìm thấy|total-records"):
        mod.generate_plan_and_token(
            catalog=catalog,
            s3_client=s3_client,
            baseline_dir=baseline_dir,
            landing_backup_dir=backup_dir,
            bucket="lakehouse",
        )


def test_check_prerequisites_fails_closed_when_catalog_raises(tmp_path: Path):
    mod = _load_module()
    second_table = mod.BASELINE_REQUIRED_TABLES[1]
    second_short = second_table.split(".")[-1]

    catalog = FakeCatalog(
        namespaces={"curated": _BASE_SHORTS},
    )

    def broken_list_namespaces():
        raise ConnectionError("HMS Metastore connection timeout")

    catalog.list_namespaces = broken_list_namespaces

    s3_client = FakeS3Client([])
    baseline_dir = _setup_valid_baseline(
        tmp_path / "baseline",
        dict(_BASE_TABLES),
    )
    backup_dir = _setup_landing_backup(tmp_path / "backup", [])

    with pytest.raises(ConnectionError, match="HMS Metastore connection timeout"):
        mod.check_prerequisites(
            catalog=catalog,
            s3_client=s3_client,
            baseline_dir=baseline_dir,
            landing_backup_dir=backup_dir,
            bucket="lakehouse",
        )


def test_execute_wipe_drops_views_via_hms_client():
    mod = _load_module()

    catalog = FakeCatalog(
        namespaces={"fx_std": ["some_table"]},
    )

    class FakeHMSClient:
        def __init__(self):
            self.dropped_views = []

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            pass

        def get_all_tables(self, db_name: str):
            if db_name == "fx_std":
                return ["some_table", "std_cm_rewrite_floor_probe"]
            return []

        def drop_table(self, dbname: str, name: str, deleteData: bool = False):
            self.dropped_views.append((dbname, name, deleteData))

    hms_client = FakeHMSClient()
    catalog._client = hms_client

    plan = {
        "tables_to_drop": ["fx_std.some_table"],
        "namespaces_to_drop": ["fx_std"],
        "minio_prefixes_to_delete": ["landing/"],
        "bucket": "lakehouse",
    }
    token = mod.compute_token(plan)

    rm_commands = []
    mod.execute_wipe(
        plan=plan,
        token=token,
        confirm_token=token,
        catalog=catalog,
        rm_runner=lambda cmd: rm_commands.append(cmd),
    )

    assert "fx_std.some_table" in catalog.dropped_tables
    assert ("fx_std", "std_cm_rewrite_floor_probe", False) in hms_client.dropped_views
    assert "fx_std" in catalog.dropped_namespaces


