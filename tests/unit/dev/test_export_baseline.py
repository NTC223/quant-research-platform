from __future__ import annotations

import datetime
import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from scripts.dev.export_baseline import (
    MART_COMPARE_COLUMNS,
    build_inventory,
    export_table_by_year,
    main,
    measure_bucket_usage,
)


class MockColumn:
    def __init__(self, name: str) -> None:
        self.name = name


class MockSchema:
    def __init__(self, col_names: list[str]) -> None:
        self.names = list(col_names)
        self.columns = [MockColumn(c) for c in col_names]


class MockSnapshot:
    def __init__(self, snapshot_id: int, summary: dict[str, Any]) -> None:
        self.snapshot_id = snapshot_id
        self.summary = summary


class MockIcebergTable:
    def __init__(
        self,
        identifier: tuple[str, ...],
        arrow_table: pa.Table,
        location: str,
        snapshot_id: int | None = 10001,
        summary: dict[str, Any] | None = None,
    ) -> None:
        self._identifier = identifier
        self._table = arrow_table
        self._location = location
        self._snapshot_id = snapshot_id
        self._summary = summary if summary is not None else {
            "total-records": str(arrow_table.num_rows),
            "data_build_id": "2026-10-15T01-00-00Z",
            "raw_log_applied_through": "2026-10-14",
        }

    def name(self) -> tuple[str, ...]:
        return self._identifier

    def location(self) -> str:
        return self._location

    def current_snapshot(self) -> MockSnapshot | None:
        if self._snapshot_id is None:
            return None
        return MockSnapshot(self._snapshot_id, self._summary)

    def schema(self) -> MockSchema:
        return MockSchema(self._table.column_names)

    def scan(self, row_filter: Any = None, selected_fields: tuple[str, ...] = ("*",)) -> Any:
        filtered = self._table
        if row_filter is not None and "date >=" in str(row_filter):
            import re
            import pyarrow.compute as pc

            m = re.search(r"date >= '(\d{4})-\d{2}-\d{2}'", str(row_filter))
            if m:
                target_year = int(m.group(1))
                d_col = self._table["date"]
                try:
                    y_col = pc.year(d_col)
                except Exception:
                    y_col = pc.year(pc.cast(d_col, pa.date32()))
                mask = pc.equal(y_col, target_year)
                filtered = filtered.filter(mask)

        if selected_fields and selected_fields != ("*",):
            cols = [c for c in selected_fields if c in filtered.column_names]
            filtered = filtered.select(cols)

        class _ScanWrapper:
            def __init__(self, tbl: pa.Table) -> None:
                self._tbl = tbl

            def to_arrow(self) -> pa.Table:
                return self._tbl

        return _ScanWrapper(filtered)


class MockCatalog:
    def __init__(self, tables_by_ns: dict[str, list[MockIcebergTable]]) -> None:
        self._tables_by_ns = tables_by_ns
        self._table_map: dict[str, MockIcebergTable] = {}
        for ns, tbls in tables_by_ns.items():
            for t in tbls:
                ident = ".".join(t.name())
                self._table_map[ident] = t

    def list_namespaces(self) -> list[tuple[str, ...]]:
        return [(ns,) for ns in self._tables_by_ns]

    def list_tables(self, namespace: str | tuple[str, ...]) -> list[tuple[str, ...]]:
        ns_str = namespace[0] if isinstance(namespace, (tuple, list)) else namespace
        return [t.name() for t in self._tables_by_ns.get(ns_str, [])]

    def load_table(self, identifier: str | tuple[str, ...]) -> MockIcebergTable:
        ident_str = ".".join(identifier) if isinstance(identifier, (tuple, list)) else identifier
        if ident_str not in self._table_map:
            raise KeyError(f"Table not found: {ident_str}")
        return self._table_map[ident_str]


def _make_sample_arrow_table(years: list[int] | None = None, include_unwanted: bool = True) -> pa.Table:
    if years is None:
        years = [2021, 2021, 2022]
    n = len(years)
    dates = [datetime.date(y, 6, 15) for y in years]
    data: dict[str, Any] = {
        "date": pa.array(dates),
        "security_id": pa.array([100 + (i % 5) for i in range(n)]),
        "symbol": pa.array([f"SYM{i % 5}" for i in range(n)]),
        "raw_close": pa.array([100.0 + i for i in range(n)]),
        "returns": pa.array([0.01 * (i + 1) for i in range(n)]),
    }
    if include_unwanted:
        data["unwanted_internal_flag"] = pa.array([i % 2 for i in range(n)])
        data["temporary_debug_col"] = pa.array([f"debug_{i}" for i in range(n)])
    return pa.table(data)


def test_measure_bucket_usage_mock() -> None:
    fake_output = "4.4GiB\t343 objects\tlakehouse/landing\n"
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout=fake_output, stderr="")
        usage = measure_bucket_usage(container="minio", bucket="lakehouse", prefixes=("landing/", "warehouse/"))

        assert mock_run.call_count == 2
        first_call_args = mock_run.call_args_list[0][0][0]
        assert first_call_args == ["docker", "exec", "minio", "mc", "du", "local/lakehouse/landing/"]
        assert usage["landing/"] == fake_output.strip()
        assert usage["warehouse/"] == fake_output.strip()


def test_measure_bucket_usage_error_raises() -> None:
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=1, stdout="", stderr="Container not running")
        with pytest.raises(RuntimeError, match="mc du thất bại"):
            measure_bucket_usage(container="minio", bucket="lakehouse", prefixes=("landing/",))


def test_inventory_has_required_keys_for_all_tables_and_namespaces() -> None:
    tbl_raw = MockIcebergTable(
        ("raw", "raw_sharadar_tickers"),
        _make_sample_arrow_table([2021]),
        "s3a://lakehouse/warehouse/raw.db/raw_sharadar_tickers",
        snapshot_id=111,
        summary={"total-records": "1", "data_build_id": "b1", "raw_log_applied_through": "2026-10-14"},
    )
    tbl_std = MockIcebergTable(
        ("standardize", "std_sharadar_sep"),
        _make_sample_arrow_table([2021]),
        "s3a://lakehouse/warehouse/standardize.db/std_sharadar_sep",
        snapshot_id=222,
        summary={"total-records": "1", "data_build_id": "b2", "raw_log_applied_through": "2026-10-14"},
    )
    tbl_cur = MockIcebergTable(
        ("curated", "zz_old_basis_alpha_fields"),
        _make_sample_arrow_table([2021, 2022]),
        "s3a://lakehouse/warehouse/curated.db/zz_old_basis_alpha_fields",
        snapshot_id=333,
        summary={"total-records": "2", "data_build_id": "b3", "raw_log_applied_through": None},
    )
    tbl_default_empty = MockIcebergTable(
        ("default", "empty_tbl"),
        pa.table({"date": pa.array([], type=pa.date32())}),
        "s3a://lakehouse/warehouse/default.db/empty_tbl",
        snapshot_id=None,
        summary=None,
    )

    catalog = MockCatalog({
        "raw": [tbl_raw],
        "standardize": [tbl_std],
        "curated": [tbl_cur],
        "default": [tbl_default_empty],
    })

    bucket_usage = {
        "landing/": "4.4GiB\t343 objects\tlakehouse/landing",
        "warehouse/": "12.0GiB\t2150 objects\tlakehouse/warehouse",
    }

    inv = build_inventory(catalog, bucket_usage=bucket_usage)

    assert "tables" in inv
    assert "bucket_usage" in inv
    assert inv["bucket_usage"] == bucket_usage

    expected_tables = [
        "raw.raw_sharadar_tickers",
        "standardize.std_sharadar_sep",
        "curated.zz_old_basis_alpha_fields",
        "default.empty_tbl",
    ]

    for tbl_name in expected_tables:
        assert tbl_name in inv["tables"], f"Thiếu {tbl_name} trong inventory['tables']"
        entry = inv["tables"][tbl_name]
        for key in ("location", "snapshot", "total-records", "data_build_id", "raw_log_applied_through"):
            assert key in entry, f"Thiếu khoá '{key}' trong entry của {tbl_name}"

    assert inv["tables"]["raw.raw_sharadar_tickers"]["total-records"] == 1
    assert inv["tables"]["curated.zz_old_basis_alpha_fields"]["snapshot"] == 333
    assert inv["tables"]["default.empty_tbl"]["snapshot"] is None


def test_export_table_only_allowed_columns_and_partitions_by_year(tmp_path: Path) -> None:
    arrow_tbl = _make_sample_arrow_table(years=[2020, 2020, 2021, 2022], include_unwanted=True)
    mock_table = MockIcebergTable(
        ("curated", "zz_old_basis_alpha_fields"),
        arrow_tbl,
        "s3a://lakehouse/warehouse/curated.db/zz_old_basis_alpha_fields",
    )

    row_counts = export_table_by_year(
        mock_table,
        out_dir=tmp_path,
        table_name="curated.zz_old_basis_alpha_fields",
        allowed_columns=MART_COMPARE_COLUMNS,
    )

    assert row_counts == {2020: 2, 2021: 1, 2022: 1}

    tbl_dir = tmp_path / "curated.zz_old_basis_alpha_fields"
    assert tbl_dir.is_dir()

    for year, expected_count in [(2020, 2), (2021, 1), (2022, 1)]:
        part_file = tbl_dir / f"year={year}" / "part.parquet"
        assert part_file.is_file(), f"Thiếu part.parquet cho năm {year}"

        read_tbl = pq.read_table(part_file)
        assert read_tbl.num_rows == expected_count

        assert "unwanted_internal_flag" not in read_tbl.column_names
        assert "temporary_debug_col" not in read_tbl.column_names

        for expected_col in ["date", "security_id", "symbol", "raw_close", "returns"]:
            assert expected_col in read_tbl.column_names


def test_export_table_row_count_mismatch_exits_nonzero(tmp_path: Path) -> None:
    arrow_tbl = _make_sample_arrow_table(years=[2021, 2021])
    mock_table = MockIcebergTable(
        ("curated", "zz_old_basis_alpha_fields"),
        arrow_tbl,
        "s3a://lakehouse/warehouse/curated.db/zz_old_basis_alpha_fields",
    )

    with patch("pyarrow.parquet.read_table") as mock_read_table:
        corrupted_tbl = pa.table({
            "date": pa.array([datetime.date(2021, 6, 15)]),
            "security_id": pa.array([101]),
            "symbol": pa.array(["AAPL"]),
            "raw_close": pa.array([150.0]),
            "returns": pa.array([0.01]),
        })
        mock_read_table.return_value = corrupted_tbl

        with pytest.raises(SystemExit) as exc_info:
            export_table_by_year(
                mock_table,
                out_dir=tmp_path,
                table_name="curated.zz_old_basis_alpha_fields",
            )
        assert exc_info.value.code != 0


def test_main_cli_end_to_end(tmp_path: Path) -> None:
    out_dir = tmp_path / "baseline-test"

    tbl1 = MockIcebergTable(
        ("curated", "zz_old_basis_alpha_fields"),
        _make_sample_arrow_table([2021, 2022]),
        "s3a://lakehouse/warehouse/curated.db/zz_old_basis_alpha_fields",
    )
    tbl2 = MockIcebergTable(
        ("curated", "curated_fields_price_daily"),
        _make_sample_arrow_table([2021, 2022]),
        "s3a://lakehouse/warehouse/curated.db/curated_fields_price_daily",
    )
    catalog = MockCatalog({
        "curated": [tbl1, tbl2],
    })

    with patch("scripts.dev.export_baseline.load_catalog", return_value=catalog), \
         patch("scripts.dev.export_baseline.measure_bucket_usage") as mock_mc:
        mock_mc.return_value = {
            "landing/": "4.4GiB\t343 objects\tlakehouse/landing",
            "warehouse/": "12.0GiB\t2150 objects\tlakehouse/warehouse",
        }

        exit_code = main([
            "--out", str(out_dir),
            "--catalog", "default",
            "--tables", "curated.zz_old_basis_alpha_fields,curated.curated_fields_price_daily",
        ])
        assert exit_code == 0

    inv_path = out_dir / "inventory.json"
    assert inv_path.is_file()
    inv_data = json.loads(inv_path.read_text(encoding="utf-8"))

    assert "tables" in inv_data
    assert "curated.zz_old_basis_alpha_fields" in inv_data["tables"]
    assert "curated.curated_fields_price_daily" in inv_data["tables"]

    for tbl_key in ("curated.zz_old_basis_alpha_fields", "curated.curated_fields_price_daily"):
        entry = inv_data["tables"][tbl_key]
        for key in ("location", "snapshot", "total-records", "data_build_id", "raw_log_applied_through"):
            assert key in entry

    for tbl_name in ("curated.zz_old_basis_alpha_fields", "curated.curated_fields_price_daily"):
        for year in (2021, 2022):
            part = out_dir / tbl_name / f"year={year}" / "part.parquet"
            assert part.is_file()
            t = pq.read_table(part)
            assert t.num_rows == 1
            assert "unwanted_internal_flag" not in t.column_names


class DroppingScanIcebergTable(MockIcebergTable):
    def scan(self, row_filter: Any = None, selected_fields: tuple[str, ...] = ("*",)) -> Any:
        wrapper = super().scan(row_filter=row_filter, selected_fields=selected_fields)
        if row_filter is not None and "date >=" in str(row_filter):
            tbl = wrapper.to_arrow()
            if tbl.num_rows > 1:
                dropped_tbl = tbl.slice(0, tbl.num_rows - 1)

                class _DroppedWrapper:
                    def to_arrow(self) -> pa.Table:
                        return dropped_tbl

                return _DroppedWrapper()
        return wrapper


def test_export_table_scan_dropped_rows_exits_nonzero(tmp_path: Path) -> None:
    arrow_tbl = _make_sample_arrow_table(years=[2021, 2021])
    mock_table = DroppingScanIcebergTable(
        ("curated", "zz_old_basis_alpha_fields"),
        arrow_tbl,
        "s3a://lakehouse/warehouse/curated.db/zz_old_basis_alpha_fields",
    )

    with pytest.raises(SystemExit) as exc_info:
        export_table_by_year(
            mock_table,
            out_dir=tmp_path,
            table_name="curated.zz_old_basis_alpha_fields",
        )
    assert exc_info.value.code != 0


def test_export_table_snapshot_total_records_mismatch_exits_nonzero(tmp_path: Path) -> None:
    arrow_tbl = _make_sample_arrow_table(years=[2021, 2021])
    mock_table = MockIcebergTable(
        ("curated", "zz_old_basis_alpha_fields"),
        arrow_tbl,
        "s3a://lakehouse/warehouse/curated.db/zz_old_basis_alpha_fields",
        summary={"total-records": "10"},
    )

    with pytest.raises(SystemExit) as exc_info:
        export_table_by_year(
            mock_table,
            out_dir=tmp_path,
            table_name="curated.zz_old_basis_alpha_fields",
        )
    assert exc_info.value.code != 0


def test_inventory_no_root_table_aliases() -> None:
    tbl = MockIcebergTable(
        ("curated", "zz_old_basis_alpha_fields"),
        _make_sample_arrow_table([2021]),
        "s3a://lakehouse/warehouse/curated.db/zz_old_basis_alpha_fields",
    )
    catalog = MockCatalog({"curated": [tbl]})
    inv = build_inventory(catalog)

    assert set(inv.keys()) == {"tables", "bucket_usage"}
    assert "curated.zz_old_basis_alpha_fields" not in inv
    assert "curated.zz_old_basis_alpha_fields" in inv["tables"]


def test_export_table_no_symlinks_created(tmp_path: Path) -> None:
    arrow_tbl = _make_sample_arrow_table(years=[2021])
    mock_table = MockIcebergTable(
        ("curated", "zz_old_basis_alpha_fields"),
        arrow_tbl,
        "s3a://lakehouse/warehouse/curated.db/zz_old_basis_alpha_fields",
    )
    export_table_by_year(mock_table, out_dir=tmp_path, table_name="curated.zz_old_basis_alpha_fields")

    short_name = "zz_old_basis_alpha_fields"
    assert not (tmp_path / short_name).exists(), "Không được tạo symlink tên ngắn"
    assert (tmp_path / "curated.zz_old_basis_alpha_fields").is_dir()


def test_export_table_with_date_null_verified_against_snapshot_total(tmp_path: Path) -> None:
    dates = [datetime.date(2021, 6, 15), datetime.date(2021, 6, 16), None]
    tbl_data = {
        "date": pa.array(dates),
        "security_id": pa.array([101, 102, 103]),
        "symbol": pa.array(["A", "B", "C"]),
        "raw_close": pa.array([10.0, 20.0, 30.0]),
        "returns": pa.array([0.01, 0.02, 0.03]),
    }
    arrow_tbl = pa.table(tbl_data)
    mock_table = MockIcebergTable(
        ("curated", "zz_old_basis_alpha_fields"),
        arrow_tbl,
        "s3a://lakehouse/warehouse/curated.db/zz_old_basis_alpha_fields",
        summary={"total-records": "3"},
    )

    row_counts = export_table_by_year(
        mock_table,
        out_dir=tmp_path,
        table_name="curated.zz_old_basis_alpha_fields",
    )
    assert row_counts == {2021: 2}

    mock_table_mismatch = MockIcebergTable(
        ("curated", "zz_old_basis_alpha_fields"),
        arrow_tbl,
        "s3a://lakehouse/warehouse/curated.db/zz_old_basis_alpha_fields",
        summary={"total-records": "4"},
    )
    with pytest.raises(SystemExit) as exc_info:
        export_table_by_year(
            mock_table_mismatch,
            out_dir=tmp_path,
            table_name="curated.zz_old_basis_alpha_fields",
        )
    assert exc_info.value.code != 0

