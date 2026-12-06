from __future__ import annotations

import datetime as dt
import polars as pl
import pyarrow as pa
import pytest

from alpha_engine import iceberg_reader
from alpha_engine.basis import BASIS_PRICE_COL, BASIS_SPLIT_COL, MART_PRICE_FACTOR, MART_SPLIT_FACTOR
from alpha_engine.entity import ENTITY_KEY


def _build_mock_catalog():
    scanned_tables: list[str] = []
    scanned_fields: dict[str, tuple[str, ...]] = {}

    class _Scan:
        def __init__(self, table_name: str, selected_fields: tuple[str, ...], row_filter=None):
            self.table_name = table_name
            self.selected_fields = selected_fields
            self.row_filter = row_filter

        def to_arrow(self):
            if self.table_name == "curated.curated_fields_price_daily":
                data = {
                    "date": [dt.date(2024, 1, 2), dt.date(2024, 1, 2), dt.date(2024, 1, 3)],
                    ENTITY_KEY: ["SEC1", "SEC2", "SEC1"],
                    "raw_close": [10.0, 20.0, 11.0],
                    MART_PRICE_FACTOR: [1.0, 1.0, 1.0],
                    MART_SPLIT_FACTOR: [1.0, 1.0, 1.0],
                }
            elif self.table_name == "curated.curated_fields_vwap_daily":
                data = {
                    "date": [dt.date(2024, 1, 2), dt.date(2024, 1, 2), dt.date(2024, 1, 3)],
                    ENTITY_KEY: ["SEC1", "SEC2", "SEC1"],
                    "raw_vwap": [10.5, 20.5, 11.2],
                }
            elif self.table_name == "curated.curated_fields_fundamental_daily":
                data = {
                    "date": [dt.date(2024, 1, 2)],
                    ENTITY_KEY: ["SEC1"],
                    "total_assets": [100.0],
                }
            elif self.table_name == "curated.curated_fields_ratios_daily":
                data = {
                    "date": [dt.date(2024, 1, 2), dt.date(2024, 1, 2)],
                    ENTITY_KEY: ["SEC1", "SEC2"],
                    "pe": [15.0, 25.0],
                }
            elif self.table_name == "curated.curated_macro_daily":
                data = {
                    "date": [dt.date(2024, 1, 2), dt.date(2024, 1, 3)],
                    "vix": [13.5, 14.0],
                }
            else:
                raise ValueError(f"Unexpected table scanned: {self.table_name}")

            if self.row_filter is not None and "date" in data:
                def _extract_bounds(expr):
                    min_d = None
                    max_d = None
                    if hasattr(expr, "left") and hasattr(expr, "right"):
                        min1, max1 = _extract_bounds(expr.left)
                        min2, max2 = _extract_bounds(expr.right)
                        min_d = max(filter(None, [min1, min2]), default=None)
                        max_d = min(filter(None, [max1, max2]), default=None)
                    elif hasattr(expr, "term") and hasattr(expr, "literal"):
                        term_name = getattr(expr.term, "name", str(expr.term))
                        if term_name == "date":
                            lit_val = getattr(expr.literal, "value", expr.literal)
                            if isinstance(lit_val, int):
                                lit_val = dt.date(1970, 1, 1) + dt.timedelta(days=lit_val)
                            if type(expr).__name__ == "GreaterThanOrEqual":
                                min_d = lit_val
                            elif type(expr).__name__ == "LessThanOrEqual":
                                max_d = lit_val
                    return min_d, max_d

                min_date, max_date = _extract_bounds(self.row_filter)
                indices = [
                    i for i, d in enumerate(data["date"])
                    if (min_date is None or d >= min_date) and (max_date is None or d <= max_date)
                ]
                data = {k: [v[i] for i in indices] for k, v in data.items()}

            return pa.table({k: data[k] for k in self.selected_fields if k in data})

    class _Table:
        def __init__(self, name: str):
            self.name = name

        def scan(self, selected_fields=(), row_filter=None, **kwargs):
            scanned_tables.append(self.name)
            scanned_fields[self.name] = tuple(selected_fields)
            return _Scan(self.name, tuple(selected_fields), row_filter)

    class _Catalog:
        def load_table(self, name: str):
            return _Table(name)

    return _Catalog(), scanned_tables, scanned_fields


def test_engine_marts_and_tables_structure():
    assert hasattr(iceberg_reader, "ENGINE_MARTS")
    assert isinstance(iceberg_reader.ENGINE_MARTS, dict)
    expected_marts = {
        "price": "curated.curated_fields_price_daily",
        "vwap": "curated.curated_fields_vwap_daily",
        "fundamental": "curated.curated_fields_fundamental_daily",
        "group": "curated.curated_fields_group_daily",
        "ratios": "curated.curated_fields_ratios_daily",
        "rolling": "curated.curated_fields_rolling_daily",
        "macro": "curated.curated_macro_daily",
        "universe": "curated.curated_universe_membership",
    }
    assert iceberg_reader.ENGINE_MARTS == expected_marts

    assert all("alpha_fields" not in t for t in iceberg_reader.ENGINE_TABLES)
    assert iceberg_reader.ENGINE_TABLES == [
        *expected_marts.values(),
        "curated.curated_dim_date",
    ]


def test_reads_only_needed_marts(monkeypatch):
    cat, scanned_tables, _ = _build_mock_catalog()
    monkeypatch.setattr(iceberg_reader, "latest_common_build_id", lambda c, t: "BUILD_123")
    monkeypatch.setattr(iceberg_reader, "pin", lambda c, tables, bid: {t: 101 for t in tables})

    df, prov = iceberg_reader.load_fields(
        cat,
        fields=["close"],
        win_start=dt.date(2024, 1, 1),
        end_date=dt.date(2024, 1, 5),
    )

    assert "curated.curated_fields_price_daily" in scanned_tables
    assert "curated.curated_fields_fundamental_daily" not in scanned_tables
    assert "curated.curated_fields_ratios_daily" not in scanned_tables
    assert "curated.curated_fields_vwap_daily" not in scanned_tables
    assert "curated.curated_fields_group_daily" not in scanned_tables
    assert "curated.curated_macro_daily" not in scanned_tables


def test_left_join_preserves_spine_rows(monkeypatch):
    cat, _, _ = _build_mock_catalog()
    monkeypatch.setattr(iceberg_reader, "latest_common_build_id", lambda c, t: "BUILD_123")
    monkeypatch.setattr(iceberg_reader, "pin", lambda c, tables, bid: {t: 101 for t in tables})

    df, prov = iceberg_reader.load_fields(
        cat,
        fields=["close", "total_assets"],
        win_start=dt.date(2024, 1, 1),
        end_date=dt.date(2024, 1, 5),
    )

    assert df.height == 3
    assert set(df.columns) >= {"date", ENTITY_KEY, "close", "total_assets", BASIS_PRICE_COL, BASIS_SPLIT_COL}

    sec1_day2 = df.filter((pl.col("date") == dt.date(2024, 1, 2)) & (pl.col(ENTITY_KEY) == "SEC1"))
    assert sec1_day2["close"].to_list() == [10.0]
    assert sec1_day2["total_assets"].to_list() == [100.0]

    sec2_day2 = df.filter((pl.col("date") == dt.date(2024, 1, 2)) & (pl.col(ENTITY_KEY) == "SEC2"))
    assert sec2_day2["close"].to_list() == [20.0]
    assert sec2_day2["total_assets"].to_list() == [None]

    sec1_day3 = df.filter((pl.col("date") == dt.date(2024, 1, 3)) & (pl.col(ENTITY_KEY) == "SEC1"))
    assert sec1_day3["close"].to_list() == [11.0]
    assert sec1_day3["total_assets"].to_list() == [None]


def test_provenance_lists_every_read_table(monkeypatch):
    cat, _, _ = _build_mock_catalog()
    monkeypatch.setattr(iceberg_reader, "latest_common_build_id", lambda c, t: "BUILD_123")
    monkeypatch.setattr(iceberg_reader, "pin", lambda c, tables, bid: {t: 101 for t in tables})

    _, prov1 = iceberg_reader.load_fields(
        cat,
        fields=["close"],
        win_start=dt.date(2024, 1, 1),
        end_date=dt.date(2024, 1, 5),
    )
    assert set(prov1.source_snapshot_ids.keys()) == {"curated.curated_fields_price_daily"}

    _, prov2 = iceberg_reader.load_fields(
        cat,
        fields=["close", "vix"],
        win_start=dt.date(2024, 1, 1),
        end_date=dt.date(2024, 1, 5),
    )
    assert set(prov2.source_snapshot_ids.keys()) == {
        "curated.curated_fields_price_daily",
        "curated.curated_macro_daily",
    }


def test_matching_keys_uses_horizontal_concat_matching_join_result(monkeypatch):
    cat, scanned_tables, _ = _build_mock_catalog()
    monkeypatch.setattr(iceberg_reader, "latest_common_build_id", lambda c, t: "BUILD_123")
    monkeypatch.setattr(iceberg_reader, "pin", lambda c, tables, bid: {t: 101 for t in tables})

    df, prov = iceberg_reader.load_fields(
        cat,
        fields=["close", "vwap"],
        win_start=dt.date(2024, 1, 1),
        end_date=dt.date(2024, 1, 5),
    )

    assert df.height == 3
    assert "close" in df.columns and "vwap" in df.columns

    price_df = pl.DataFrame({
        "date": [dt.date(2024, 1, 2), dt.date(2024, 1, 2), dt.date(2024, 1, 3)],
        ENTITY_KEY: ["SEC1", "SEC2", "SEC1"],
        "close": [10.0, 20.0, 11.0],
        BASIS_PRICE_COL: [1.0, 1.0, 1.0],
        BASIS_SPLIT_COL: [1.0, 1.0, 1.0],
    }).sort(["date", ENTITY_KEY])
    vwap_df = pl.DataFrame({
        "date": [dt.date(2024, 1, 2), dt.date(2024, 1, 2), dt.date(2024, 1, 3)],
        ENTITY_KEY: ["SEC1", "SEC2", "SEC1"],
        "vwap": [10.5, 20.5, 11.2],
    }).sort(["date", ENTITY_KEY])

    expected_join = price_df.join(vwap_df, on=["date", ENTITY_KEY], how="left")
    expected_cols = ["date", ENTITY_KEY, "close", "vwap", BASIS_PRICE_COL, BASIS_SPLIT_COL]
    assert df.select(expected_cols).equals(expected_join.select(expected_cols))


def test_mismatched_keys_falls_back_to_join_without_losing_rows(monkeypatch):
    cat, _, _ = _build_mock_catalog()
    monkeypatch.setattr(iceberg_reader, "latest_common_build_id", lambda c, t: "BUILD_123")
    monkeypatch.setattr(iceberg_reader, "pin", lambda c, tables, bid: {t: 101 for t in tables})

    df, prov = iceberg_reader.load_fields(
        cat,
        fields=["close", "total_assets"],
        win_start=dt.date(2024, 1, 1),
        end_date=dt.date(2024, 1, 5),
    )

    assert df.height == 3
    null_assets = df.filter(pl.col("total_assets").is_null())
    assert null_assets.height == 2
    present_asset = df.filter(pl.col("total_assets").is_not_null())
    assert present_asset.height == 1
    assert present_asset["total_assets"].to_list() == [100.0]


def test_rows_after_ready_through_not_read():
    from pipelines.modeling.build_log import BuildRow

    cat, _, _ = _build_mock_catalog()
    build = BuildRow(
        data_build_id="BUILD_RT",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={"curated.curated_fields_price_daily": 101},
        ready_through={"curated.curated_fields_price_daily": dt.date(2024, 1, 2)},
        endpoint_watermark={},
    )

    df, prov = iceberg_reader.load_fields(
        cat,
        fields=["close"],
        win_start=dt.date(2024, 1, 1),
        end_date=dt.date(2024, 1, 5),
        build=build,
    )

    assert df.height == 2
    assert set(df["date"].to_list()) == {dt.date(2024, 1, 2)}
    assert dt.date(2024, 1, 3) not in df["date"].to_list()


def test_unknown_build_id_raises_value_error(monkeypatch):
    from pipelines.modeling import build_log

    cat, _, _ = _build_mock_catalog()

    def _missing_build(c, bid):
        raise ValueError(f"Build '{bid}' not found in curated_build_log")

    monkeypatch.setattr(build_log, "build_by_id", _missing_build)

    with pytest.raises(ValueError, match="not found in curated_build_log"):
        iceberg_reader.load_fields(
            cat,
            fields=["close"],
            win_start=dt.date(2024, 1, 1),
            end_date=dt.date(2024, 1, 5),
            build_id="NON_EXISTENT_BUILD",
        )


def test_pin_missing_table_raises_value_error(monkeypatch):
    from pipelines.modeling import build_log

    cat, _, _ = _build_mock_catalog()

    row = build_log.BuildRow(
        data_build_id="BUILD_PARTIAL",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={"curated.curated_fields_price_daily": 101},
        ready_through={},
        endpoint_watermark={},
    )
    monkeypatch.setattr(build_log, "build_by_id", lambda c, bid: row)

    with pytest.raises(ValueError, match="no snapshot carries"):
        iceberg_reader.pin(
            cat,
            ["curated.curated_fields_price_daily", "curated.curated_fields_vwap_daily"],
            "BUILD_PARTIAL",
        )


