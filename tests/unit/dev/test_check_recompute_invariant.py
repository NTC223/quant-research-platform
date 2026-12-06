from __future__ import annotations

import datetime as dt
import json
from unittest.mock import MagicMock

import polars as pl
import pyarrow as pa
import pytest

from scripts.dev.check_recompute_invariant import (
    D9_TABLES,
    check_table_invariant,
    check_table_invariant_files,
    compare_polars_dataframes,
    get_d9_tables,
    main,
    resolve_snapshots_for_table,
)


def _get_contract_d9() -> set[str]:
    try:
        from tests.unit.analytics.test_curated_incremental_contract import D9
        return set(D9)
    except Exception:
        pass
    import ast
    from pathlib import Path
    repo_root = Path(__file__).resolve().parents[3]
    contract_file = repo_root / "tests" / "unit" / "analytics" / "test_curated_incremental_contract.py"
    tree = ast.parse(contract_file.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "D9":
                    if isinstance(node.value, ast.Set):
                        return {elt.value for elt in node.value.elts if isinstance(elt, ast.Constant)}
    raise RuntimeError("Không tìm thấy set D9 trong test_curated_incremental_contract.py")


CONTRACT_D9 = _get_contract_d9()


def test_identical_dataframes_returns_zero_diff():
    df_before = pl.DataFrame({
        "date": [dt.date(2026, 9, 1), dt.date(2026, 9, 2)],
        "security_id": ["SEC1", "SEC2"],
        "price": [10.5, 20.25],
        "volume": [1000, 2000],
    })
    df_after = pl.DataFrame({
        "date": [dt.date(2026, 9, 1), dt.date(2026, 9, 2)],
        "security_id": ["SEC1", "SEC2"],
        "price": [10.5, 20.25],
        "volume": [1000, 2000],
    })

    result = compare_polars_dataframes(df_before, df_after, recompute_from=dt.date(2026, 10, 1))

    assert result["rows_before"] == 2
    assert result["rows_after"] == 2
    assert result["only_before"] == 0
    assert result["only_after"] == 0


def test_double_diff_at_old_date_reports_mismatch():
    df_before = pl.DataFrame({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["SEC1"],
        "price": [10.5],
    })
    df_after = pl.DataFrame({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["SEC1"],
        "price": [10.5 + 1e-15],
    })

    result = compare_polars_dataframes(df_before, df_after, recompute_from=dt.date(2026, 10, 1))

    assert result["rows_before"] == 1
    assert result["rows_after"] == 1
    assert result["only_before"] == 1
    assert result["only_after"] == 1


def test_new_row_at_or_after_recompute_from_is_ignored():
    df_before = pl.DataFrame({
        "date": [dt.date(2026, 9, 1), dt.date(2026, 9, 15)],
        "security_id": ["SEC1", "SEC2"],
        "price": [10.0, 20.0],
    })
    df_after = pl.DataFrame({
        "date": [dt.date(2026, 9, 1), dt.date(2026, 9, 15), dt.date(2026, 10, 1), dt.date(2026, 10, 5)],
        "security_id": ["SEC1", "SEC2", "SEC1", "SEC2"],
        "price": [10.0, 20.0, 10.5, 21.0],
    })

    result = compare_polars_dataframes(df_before, df_after, recompute_from=dt.date(2026, 10, 1))

    assert result["rows_before"] == 2
    assert result["rows_after"] == 2
    assert result["only_before"] == 0
    assert result["only_after"] == 0


def test_macro_table_without_security_id():
    df_before = pl.DataFrame({
        "date": [dt.date(2026, 9, 2), dt.date(2026, 9, 1)],
        "gdp": [100.0, 99.5],
        "vix": [15.2, 14.8],
    })
    df_after = pl.DataFrame({
        "date": [dt.date(2026, 9, 1), dt.date(2026, 9, 2)],
        "gdp": [99.5, 100.0],
        "vix": [14.8, 15.2],
    })

    result = compare_polars_dataframes(df_before, df_after, recompute_from=dt.date(2026, 10, 1))

    assert result["rows_before"] == 2
    assert result["rows_after"] == 2
    assert result["only_before"] == 0
    assert result["only_after"] == 0

    df_after_changed = df_after.with_columns(
        pl.when(pl.col("date") == dt.date(2026, 9, 1))
        .then(pl.col("vix") + 1e-15)
        .otherwise(pl.col("vix"))
        .alias("vix")
    )
    result_changed = compare_polars_dataframes(df_before, df_after_changed, recompute_from=dt.date(2026, 10, 1))
    assert result_changed["only_before"] == 1
    assert result_changed["only_after"] == 1


def test_row_removed_at_old_date_reports_only_before():
    df_before = pl.DataFrame({
        "date": [dt.date(2026, 9, 1), dt.date(2026, 9, 2)],
        "security_id": ["SEC1", "SEC2"],
        "price": [10.0, 20.0],
    })
    df_after = pl.DataFrame({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["SEC1"],
        "price": [10.0],
    })

    result = compare_polars_dataframes(df_before, df_after, recompute_from=dt.date(2026, 10, 1))

    assert result["rows_before"] == 2
    assert result["rows_after"] == 1
    assert result["only_before"] == 1
    assert result["only_after"] == 0


def test_d9_tables_list_completeness():
    tables = get_d9_tables()
    assert len(tables) == len(CONTRACT_D9)
    assert set(tables) == CONTRACT_D9


def test_resolve_snapshots_for_stamped_table():
    mock_table = MagicMock()

    snap0 = MagicMock(snapshot_id=100, summary=MagicMock(additional_properties={"data_build_id": "2026-10-10T00-00-00Z"}))
    snap1 = MagicMock(snapshot_id=101, summary=MagicMock(additional_properties={"data_build_id": "2026-10-11T00-00-00Z"}))

    mock_table.metadata.snapshots = [snap0, snap1]
    mock_table.current_snapshot.return_value = snap1

    before_id, after_id = resolve_snapshots_for_table(mock_table)
    assert before_id == 100
    assert after_id == 101


def test_resolve_snapshots_for_unstamped_table():
    mock_table = MagicMock()

    snap0 = MagicMock(snapshot_id=200, timestamp_ms=1000, summary=MagicMock(additional_properties={}))
    snap1 = MagicMock(snapshot_id=201, timestamp_ms=2000, summary=MagicMock(additional_properties={}))

    mock_table.metadata.snapshots = [snap0, snap1]
    mock_table.current_snapshot.return_value = snap1

    before_id, after_id = resolve_snapshots_for_table(mock_table, before_timestamp_ms=1000)
    assert before_id == 200
    assert after_id == 201


def test_resolve_snapshots_for_unstamped_table_with_multiple_commits():
    mock_table = MagicMock()

    snap0 = MagicMock(snapshot_id=200, timestamp_ms=900, summary=MagicMock(additional_properties={}))
    snap1 = MagicMock(snapshot_id=201, timestamp_ms=1200, summary=MagicMock(additional_properties={}))
    snap2 = MagicMock(snapshot_id=202, timestamp_ms=1500, summary=MagicMock(additional_properties={}))
    snap3 = MagicMock(snapshot_id=203, timestamp_ms=1800, summary=MagicMock(additional_properties={}))

    mock_table.metadata.snapshots = [snap0, snap1, snap2, snap3]
    mock_table.current_snapshot.return_value = snap3

    before_id, after_id = resolve_snapshots_for_table(mock_table, before_timestamp_ms=1000)
    assert before_id == 200
    assert after_id == 203


def test_resolve_snapshots_for_unstamped_table_with_no_new_commit():
    mock_table = MagicMock()

    snap0 = MagicMock(snapshot_id=300, timestamp_ms=500, summary=MagicMock(additional_properties={}))
    snap1 = MagicMock(snapshot_id=301, timestamp_ms=900, summary=MagicMock(additional_properties={}))

    mock_table.metadata.snapshots = [snap0, snap1]
    mock_table.current_snapshot.return_value = snap1

    before_id, after_id = resolve_snapshots_for_table(mock_table, before_timestamp_ms=1000)
    assert before_id == 301
    assert after_id == 301


def test_resolve_snapshots_using_reference_table():
    mock_engine = MagicMock()
    eng_snap0 = MagicMock(snapshot_id=10, timestamp_ms=1000, summary=MagicMock(additional_properties={"data_build_id": "b1"}))
    eng_snap1 = MagicMock(snapshot_id=11, timestamp_ms=2000, summary=MagicMock(additional_properties={"data_build_id": "b2"}))
    mock_engine.metadata.snapshots = [eng_snap0, eng_snap1]
    mock_engine.current_snapshot.return_value = eng_snap1

    mock_internal = MagicMock()
    int_snap0 = MagicMock(snapshot_id=400, timestamp_ms=950, summary=MagicMock(additional_properties={}))
    int_snap1 = MagicMock(snapshot_id=401, timestamp_ms=1300, summary=MagicMock(additional_properties={}))
    int_snap2 = MagicMock(snapshot_id=402, timestamp_ms=1600, summary=MagicMock(additional_properties={}))
    mock_internal.metadata.snapshots = [int_snap0, int_snap1, int_snap2]
    mock_internal.current_snapshot.return_value = int_snap2

    before_id, after_id = resolve_snapshots_for_table(mock_internal, reference_table=mock_engine)
    assert before_id == 400
    assert after_id == 402


def test_check_table_invariant_runs_scan_and_comparison():
    mock_table = MagicMock()

    arrow_t1 = pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["SEC1"],
        "close": [50.0],
    })
    arrow_t2 = pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["SEC1"],
        "close": [50.0],
    })

    scan1 = MagicMock()
    scan1.to_arrow.return_value = arrow_t1
    scan2 = MagicMock()
    scan2.to_arrow.return_value = arrow_t2

    mock_table.scan.side_effect = [scan1, scan2]

    res = check_table_invariant(
        mock_table,
        table_name="curated.curated_fields_price_daily",
        before_snapshot_id=100,
        after_snapshot_id=101,
        recompute_from=dt.date(2026, 10, 1),
    )

    assert res["table"] == "curated.curated_fields_price_daily"
    assert res["rows_before"] == 1
    assert res["rows_after"] == 1
    assert res["only_before"] == 0
    assert res["only_after"] == 0


def test_cli_single_table(capsys):
    mock_catalog = MagicMock()
    mock_table = MagicMock()

    arrow_t = pa.Table.from_pydict({
        "date": [dt.date(2026, 9, 1)],
        "security_id": ["SEC1"],
        "close": [50.0],
    })
    scan = MagicMock()
    scan.to_arrow.return_value = arrow_t
    mock_table.scan.return_value = scan
    mock_catalog.load_table.return_value = mock_table

    exit_code = main([
        "--table", "curated.curated_fields_price_daily",
        "--before-snapshot", "100",
        "--after-snapshot", "101",
        "--recompute-from", "2026-10-01",
    ], catalog=mock_catalog)

    assert exit_code == 0
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["table"] == "curated.curated_fields_price_daily"
    assert data["rows_before"] == 1
    assert data["rows_after"] == 1
    assert data["only_before"] == 0
    assert data["only_after"] == 0


def test_cli_single_table_with_mismatch(capsys):
    mock_catalog = MagicMock()
    mock_table = MagicMock()

    arrow_t1 = pa.Table.from_pydict({"date": [dt.date(2026, 9, 1)], "security_id": ["S1"], "price": [10.0]})
    arrow_t2 = pa.Table.from_pydict({"date": [dt.date(2026, 9, 1)], "security_id": ["S1"], "price": [10.0 + 1e-15]})
    scan1, scan2 = MagicMock(), MagicMock()
    scan1.to_arrow.return_value = arrow_t1
    scan2.to_arrow.return_value = arrow_t2
    mock_table.scan.side_effect = [scan1, scan2]
    mock_catalog.load_table.return_value = mock_table

    exit_code = main([
        "--table", "curated.curated_fields_price_daily",
        "--before-snapshot", "100",
        "--after-snapshot", "101",
        "--recompute-from", "2026-10-01",
    ], catalog=mock_catalog)

    assert exit_code == 1
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["only_before"] == 1
    assert data["only_after"] == 1


def test_cli_all_d9_success(capsys):
    mock_catalog = MagicMock()

    engine_specs = {
        "curated_fields_price_daily": {"before": (10, 1000), "after": (11, 2000)},
        "curated_macro_daily": {"before": (12, 1010), "after": (13, 2010)},
        "curated_universe_membership": {"before": (14, 1020), "after": (15, 2020)},
        "curated_dim_date": {"before": (16, 1030), "after": (17, 2030)},
    }

    scanned_snapshots = {}

    def get_table(name: str):
        t = MagicMock()
        t_short = name.split(".")[-1]
        if t_short in engine_specs:
            spec = engine_specs[t_short]
            snap0 = MagicMock(snapshot_id=spec["before"][0], timestamp_ms=spec["before"][1], summary=MagicMock(additional_properties={"data_build_id": "b1"}))
            snap1 = MagicMock(snapshot_id=spec["after"][0], timestamp_ms=spec["after"][1], summary=MagicMock(additional_properties={"data_build_id": "b2"}))
            t.metadata.snapshots = [snap0, snap1]
            t.current_snapshot.return_value = snap1
        elif t_short == "__spine_daily":
            snap0 = MagicMock(snapshot_id=200, timestamp_ms=900, summary=MagicMock(additional_properties={}))
            snap1 = MagicMock(snapshot_id=201, timestamp_ms=1200, summary=MagicMock(additional_properties={}))
            snap2 = MagicMock(snapshot_id=202, timestamp_ms=1500, summary=MagicMock(additional_properties={}))
            snap3 = MagicMock(snapshot_id=203, timestamp_ms=1600, summary=MagicMock(additional_properties={}))
            snap4 = MagicMock(snapshot_id=204, timestamp_ms=1800, summary=MagicMock(additional_properties={}))
            t.metadata.snapshots = [snap0, snap1, snap2, snap3, snap4]
            t.current_snapshot.return_value = snap4
        elif t_short == "__fam_price":
            snap0 = MagicMock(snapshot_id=300, timestamp_ms=500, summary=MagicMock(additional_properties={}))
            snap1 = MagicMock(snapshot_id=301, timestamp_ms=900, summary=MagicMock(additional_properties={}))
            t.metadata.snapshots = [snap0, snap1]
            t.current_snapshot.return_value = snap1
        else:
            snap0 = MagicMock(snapshot_id=20, timestamp_ms=950, summary=MagicMock(additional_properties={}))
            snap1 = MagicMock(snapshot_id=21, timestamp_ms=1500, summary=MagicMock(additional_properties={}))
            snap2 = MagicMock(snapshot_id=22, timestamp_ms=1600, summary=MagicMock(additional_properties={}))
            t.metadata.snapshots = [snap0, snap1, snap2]
            t.current_snapshot.return_value = snap2

        def fake_scan(snapshot_id, row_filter=None):
            scanned_snapshots.setdefault(t_short, []).append(snapshot_id)
            scan = MagicMock()
            arrow_t = pa.Table.from_pydict({"date": [dt.date(2026, 9, 1)], "val": [1.0]})
            scan.to_arrow.return_value = arrow_t
            return scan

        t.scan.side_effect = fake_scan
        return t

    mock_catalog.load_table.side_effect = get_table

    exit_code = main([
        "--all-d9",
        "--namespace", "curated",
        "--recompute-from", "2026-10-01",
    ], catalog=mock_catalog)

    assert exit_code == 0
    out = capsys.readouterr().out
    results = json.loads(out)
    assert len(results) == len(CONTRACT_D9)
    for r in results:
        assert r["only_before"] == 0
        assert r["only_after"] == 0

    assert scanned_snapshots["curated_fields_price_daily"] == [10, 11]
    assert scanned_snapshots["curated_macro_daily"] == [12, 13]
    assert scanned_snapshots["curated_universe_membership"] == [14, 15]
    assert scanned_snapshots["curated_dim_date"] == [16, 17]

    assert scanned_snapshots["__spine_daily"] == [200, 204]
    assert scanned_snapshots["__fam_price"] == [301, 301]

    for t_name in [
        "__fam_vwap",
        "__fam_group",
        "__fam_fundamental",
        "__fam_ratios",
        "__fam_ttm",
        "__fam_earnings",
    ]:
        assert scanned_snapshots[t_name] == [20, 22]


def test_cli_all_d9_mismatch_exits_one(capsys):
    mock_catalog = MagicMock()

    tables = get_d9_tables()
    engine_specs = {
        "curated_fields_price_daily": {"before": (10, 1000), "after": (11, 2000)},
        "curated_macro_daily": {"before": (12, 1010), "after": (13, 2010)},
        "curated_universe_membership": {"before": (14, 1020), "after": (15, 2020)},
        "curated_dim_date": {"before": (16, 1030), "after": (17, 2030)},
    }

    def get_table(name: str):
        t = MagicMock()
        t_short = name.split(".")[-1]
        if t_short in engine_specs:
            spec = engine_specs[t_short]
            snap0 = MagicMock(snapshot_id=spec["before"][0], timestamp_ms=spec["before"][1], summary=MagicMock(additional_properties={"data_build_id": "b1"}))
            snap1 = MagicMock(snapshot_id=spec["after"][0], timestamp_ms=spec["after"][1], summary=MagicMock(additional_properties={"data_build_id": "b2"}))
            t.metadata.snapshots = [snap0, snap1]
            t.current_snapshot.return_value = snap1
        else:
            snap0 = MagicMock(snapshot_id=20, timestamp_ms=950, summary=MagicMock(additional_properties={}))
            snap1 = MagicMock(snapshot_id=21, timestamp_ms=1500, summary=MagicMock(additional_properties={}))
            snap2 = MagicMock(snapshot_id=22, timestamp_ms=1600, summary=MagicMock(additional_properties={}))
            t.metadata.snapshots = [snap0, snap1, snap2]
            t.current_snapshot.return_value = snap2

        if name.endswith(tables[0]):
            a1 = pa.Table.from_pydict({"date": [dt.date(2026, 9, 1)], "val": [1.0]})
            a2 = pa.Table.from_pydict({"date": [dt.date(2026, 9, 1)], "val": [1.0 + 1e-15]})
            s1, s2 = MagicMock(), MagicMock()
            s1.to_arrow.return_value = a1
            s2.to_arrow.return_value = a2
            t.scan.side_effect = [s1, s2]
        else:
            a = pa.Table.from_pydict({"date": [dt.date(2026, 9, 1)], "val": [1.0]})
            s = MagicMock()
            s.to_arrow.return_value = a
            t.scan.return_value = s
        return t

    mock_catalog.load_table.side_effect = get_table

    exit_code = main([
        "--all-d9",
        "--namespace", "curated",
        "--recompute-from", "2026-10-01",
    ], catalog=mock_catalog)

    assert exit_code == 1
    out = capsys.readouterr().out
    results = json.loads(out)
    assert len(results) == len(CONTRACT_D9)
    assert results[0]["only_before"] == 1


def test_resolve_snapshots_for_stamped_table_ignores_passed_timestamps():
    mock_table = MagicMock()
    snap0 = MagicMock(snapshot_id=12, timestamp_ms=1010, summary=MagicMock(additional_properties={"data_build_id": "b1"}))
    snap1 = MagicMock(snapshot_id=13, timestamp_ms=2010, summary=MagicMock(additional_properties={"data_build_id": "b2"}))
    mock_table.metadata.snapshots = [snap0, snap1]
    mock_table.current_snapshot.return_value = snap1

    before_id, after_id = resolve_snapshots_for_table(
        mock_table,
        before_timestamp_ms=1000,
        after_timestamp_ms=2000,
    )
    assert before_id == 12
    assert after_id == 13


def test_get_earliest_engine_build_timestamps():
    from scripts.dev.check_recompute_invariant import get_earliest_engine_build_timestamps

    mock_catalog = MagicMock()
    engine_configs = {
        "curated_fields_price_daily": (1000, 2000),
        "curated_macro_daily": (1010, 2010),
        "curated_universe_membership": (1020, 2020),
        "curated_dim_date": (1030, 2030),
    }

    def load_table(name: str):
        t_short = name.split(".")[-1]
        if t_short in engine_configs:
            t = MagicMock()
            b_ts, a_ts = engine_configs[t_short]
            s0 = MagicMock(snapshot_id=1, timestamp_ms=b_ts, summary=MagicMock(additional_properties={"data_build_id": "b1"}))
            s1 = MagicMock(snapshot_id=2, timestamp_ms=a_ts, summary=MagicMock(additional_properties={"data_build_id": "b2"}))
            t.metadata.snapshots = [s0, s1]
            t.current_snapshot.return_value = s1
            return t
        raise ValueError(f"Unknown table {name}")

    mock_catalog.load_table.side_effect = load_table

    b_min, a_min = get_earliest_engine_build_timestamps(mock_catalog, "curated")
    assert b_min == 1000
    assert a_min == 2000


def test_resolve_snapshots_for_unstamped_table_without_timestamp_raises():
    mock_table = MagicMock()
    mock_table.metadata.snapshots = [
        MagicMock(snapshot_id=1, timestamp_ms=100, summary=MagicMock(additional_properties={})),
        MagicMock(snapshot_id=2, timestamp_ms=200, summary=MagicMock(additional_properties={})),
    ]
    mock_table.current_snapshot.return_value = mock_table.metadata.snapshots[1]

    with pytest.raises(ValueError, match="Bảng không mang data_build_id"):
        resolve_snapshots_for_table(mock_table)


def test_get_engine_build_timestamps_insufficient_snapshots_raises():
    mock_engine = MagicMock()
    mock_engine.metadata.snapshots = [
        MagicMock(snapshot_id=1, timestamp_ms=100, summary=MagicMock(additional_properties={"data_build_id": "b1"})),
    ]
    with pytest.raises(ValueError, match="chưa có build đóng dấu trước"):
        from scripts.dev.check_recompute_invariant import get_engine_build_timestamps
        get_engine_build_timestamps(mock_engine)


def test_cli_single_unstamped_table_auto_resolve(capsys):
    mock_catalog = MagicMock()

    mock_engine = MagicMock()
    eng_snap0 = MagicMock(snapshot_id=10, timestamp_ms=1000, summary=MagicMock(additional_properties={"data_build_id": "b1"}))
    eng_snap1 = MagicMock(snapshot_id=11, timestamp_ms=2000, summary=MagicMock(additional_properties={"data_build_id": "b2"}))
    mock_engine.metadata.snapshots = [eng_snap0, eng_snap1]
    mock_engine.current_snapshot.return_value = eng_snap1

    mock_fam = MagicMock()
    int_snap0 = MagicMock(snapshot_id=200, timestamp_ms=900, summary=MagicMock(additional_properties={}))
    int_snap1 = MagicMock(snapshot_id=201, timestamp_ms=1200, summary=MagicMock(additional_properties={}))
    int_snap2 = MagicMock(snapshot_id=202, timestamp_ms=1500, summary=MagicMock(additional_properties={}))
    int_snap3 = MagicMock(snapshot_id=203, timestamp_ms=1800, summary=MagicMock(additional_properties={}))
    mock_fam.metadata.snapshots = [int_snap0, int_snap1, int_snap2, int_snap3]
    mock_fam.current_snapshot.return_value = int_snap3

    arrow_t = pa.Table.from_pydict({"date": [dt.date(2026, 9, 1)], "security_id": ["S1"], "price": [10.0]})
    scan = MagicMock()
    scan.to_arrow.return_value = arrow_t
    mock_fam.scan.return_value = scan

    def get_table(name: str):
        if "curated_fields_price_daily" in name:
            return mock_engine
        if "__fam_price" in name:
            return mock_fam
        raise ValueError(f"Unknown table {name}")

    mock_catalog.load_table.side_effect = get_table

    exit_code = main([
        "--table", "curated.__fam_price",
        "--recompute-from", "2026-10-01",
    ], catalog=mock_catalog)

    assert exit_code == 0
    out = capsys.readouterr().out
    res = json.loads(out)
    assert res["table"] == "curated.__fam_price"
    assert res["only_before"] == 0
    assert res["only_after"] == 0
    assert mock_fam.scan.call_args_list[0].kwargs["snapshot_id"] == 200
    assert mock_fam.scan.call_args_list[1].kwargs["snapshot_id"] == 203


def test_check_table_invariant_year_batching_matches_old_result():
    mock_table = MagicMock()

    t2024_before = pa.Table.from_pydict({"date": [dt.date(2024, 6, 1), dt.date(2024, 12, 1)], "security_id": ["S1", "S2"], "val": [10.0, 20.0]})
    t2024_after = pa.Table.from_pydict({"date": [dt.date(2024, 6, 1), dt.date(2024, 12, 1)], "security_id": ["S1", "S2"], "val": [10.0, 20.0]})

    t2025_before = pa.Table.from_pydict({"date": [dt.date(2025, 3, 1)], "security_id": ["S1"], "val": [30.0]})
    t2025_after = pa.Table.from_pydict({"date": [dt.date(2025, 3, 1)], "security_id": ["S1"], "val": [30.0]})

    s1, s2, s3, s4 = MagicMock(), MagicMock(), MagicMock(), MagicMock()
    s1.to_arrow.return_value = t2024_before
    s2.to_arrow.return_value = t2024_after
    s3.to_arrow.return_value = t2025_before
    s4.to_arrow.return_value = t2025_after

    mock_table.scan.side_effect = [s1, s2, s3, s4]

    res = check_table_invariant(
        mock_table,
        table_name="curated.curated_fields_price_daily",
        before_snapshot_id=100,
        after_snapshot_id=101,
        recompute_from=dt.date(2026, 1, 1),
        years=[2024, 2025],
    )

    assert res["table"] == "curated.curated_fields_price_daily"
    assert res["rows_before"] == 3
    assert res["rows_after"] == 3
    assert res["only_before"] == 0
    assert res["only_after"] == 0


def test_check_table_invariant_files_mode_reports_mismatch():
    mock_table = MagicMock()

    task1 = MagicMock()
    task1.file.file_path = "s3://lakehouse/warehouse/curated/data/month=2024-01/f1.parquet"
    task2 = MagicMock()
    task2.file.file_path = "s3://lakehouse/warehouse/curated/data/month=2024-02/f2.parquet"
    task3 = MagicMock()
    task3.file.file_path = "s3://lakehouse/warehouse/curated/data/month=2024-02/f3_new.parquet"

    scan_b = MagicMock()
    scan_b.plan_files.return_value = [task1, task2]
    scan_a = MagicMock()
    scan_a.plan_files.return_value = [task1, task3]

    mock_table.scan.side_effect = [scan_b, scan_a]

    res = check_table_invariant(
        mock_table,
        table_name="curated.curated_fields_price_daily",
        before_snapshot_id=100,
        after_snapshot_id=101,
        recompute_from=dt.date(2026, 1, 1),
        mode="files",
    )

    assert res["mode"] == "files"
    assert res["files_before"] == 2
    assert res["files_after"] == 2
    assert res["only_before"] == 1
    assert res["only_after"] == 1


def test_check_table_invariant_files_mode_identical():
    mock_table = MagicMock()

    task1 = MagicMock()
    task1.file.file_path = "s3://lakehouse/warehouse/curated/data/month=2024-01/f1.parquet"
    task2 = MagicMock()
    task2.file.file_path = "s3://lakehouse/warehouse/curated/data/month=2024-02/f2.parquet"

    scan_b = MagicMock()
    scan_b.plan_files.return_value = [task1, task2]
    scan_a = MagicMock()
    scan_a.plan_files.return_value = [task1, task2]

    mock_table.scan.side_effect = [scan_b, scan_a]

    res = check_table_invariant(
        mock_table,
        table_name="curated.curated_fields_price_daily",
        before_snapshot_id=100,
        after_snapshot_id=101,
        recompute_from=dt.date(2026, 1, 1),
        mode="files",
    )

    assert res["mode"] == "files"
    assert res["files_before"] == 2
    assert res["files_after"] == 2
    assert res["only_before"] == 0
    assert res["only_after"] == 0


def test_check_table_invariant_supports_trade_date_column():
    from pyiceberg.expressions.visitors import bind
    from pyiceberg.schema import Schema
    from pyiceberg.types import DateType, DoubleType, NestedField, StringType

    iceberg_schema = Schema(
        NestedField(1, "security_id", StringType()),
        NestedField(2, "trade_date", DateType()),
        NestedField(3, "raw_close", DoubleType()),
    )

    mock_table = MagicMock()

    def fake_scan(snapshot_id=None, row_filter=None):
        if row_filter is not None:
            bind(iceberg_schema, row_filter, case_sensitive=True)
        scan = MagicMock()
        arrow_t = pa.Table.from_pydict({
            "security_id": ["SEC1"],
            "trade_date": [dt.date(2026, 9, 1)],
            "raw_close": [100.0],
        })
        scan.to_arrow.return_value = arrow_t
        return scan

    mock_table.scan.side_effect = fake_scan

    res = check_table_invariant(
        mock_table,
        table_name="curated.curated_fact_daily_price",
        before_snapshot_id=100,
        after_snapshot_id=101,
        recompute_from=dt.date(2026, 10, 1),
        years=[2026],
    )

    assert res["rows_before"] == 1
    assert res["only_before"] == 0


def test_market_cap_observation_model_file_deleted():
    from pathlib import Path
    model_path = Path(__file__).resolve().parents[3] / "analytics" / "dbt" / "models" / "curated" / "star_schema" / "curated_fact_market_cap_observation.sql"
    assert not model_path.exists()


