from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import datetime as dt
from pathlib import Path
from typing import TYPE_CHECKING, Sequence

from pyiceberg.expressions import And, EqualTo, GreaterThanOrEqual, LessThanOrEqual
import yaml
from .entity import ENTITY_KEY

if TYPE_CHECKING:
    import polars as pl

DATA_BUILD_ID_PROPERTY = "data_build_id"

ENGINE_MARTS: dict[str, str] = {
    "price": "curated.curated_fields_price_daily",
    "vwap": "curated.curated_fields_vwap_daily",
    "fundamental": "curated.curated_fields_fundamental_daily",
    "group": "curated.curated_fields_group_daily",
    "ratios": "curated.curated_fields_ratios_daily",
    "rolling": "curated.curated_fields_rolling_daily",
    "macro": "curated.curated_macro_daily",
    "universe": "curated.curated_universe_membership",
}

ENGINE_TABLES = [
    *ENGINE_MARTS.values(),
    "curated.curated_dim_date",
]


def _build_ids_in_history(table) -> set[str]:
    return {
        snapshot.summary.additional_properties[DATA_BUILD_ID_PROPERTY]
        for snapshot in table.metadata.snapshots
        if DATA_BUILD_ID_PROPERTY in snapshot.summary.additional_properties
    }


def _get_table_key(mapping: dict[str, Any], table_name: str) -> Any:
    if table_name in mapping:
        return mapping[table_name]
    short_name = table_name.split(".")[-1]
    if short_name in mapping:
        return mapping[short_name]
    qualified_name = f"curated.{short_name}"
    if qualified_name in mapping:
        return mapping[qualified_name]
    return None


def latest_common_build_id(catalog, tables: list[str]) -> str:
    from pipelines.modeling.build_log import latest_build
    row = latest_build(catalog)
    if row is not None and all(_get_table_key(row.snapshot_ids, t) is not None for t in tables):
        return row.data_build_id

    per_table = [_build_ids_in_history(catalog.load_table(t)) for t in tables]
    common = set.intersection(*per_table)
    if not common:
        raise ValueError(f"No common {DATA_BUILD_ID_PROPERTY} across {tables}")
    return max(common)


def pin(catalog, tables: list[str], build_id: str) -> dict[str, int]:
    from pipelines.modeling.build_log import build_by_id
    row = build_by_id(catalog, build_id)
    pinned = {}
    for t in tables:
        snap = _get_table_key(row.snapshot_ids, t)
        if snap is None:
            raise ValueError(f"{t}: no snapshot carries {DATA_BUILD_ID_PROPERTY}={build_id}")
        pinned[t] = snap
    return pinned


def _resolve_build(
    catalog: Any,
    build: Any | None,
    build_id: str | None,
    needed_tables: list[str],
):
    from pipelines.modeling.build_log import BuildRow, build_by_id, latest_build

    if isinstance(build, str):
        build_id = build
        build = None

    if build is not None:
        return build

    if build_id is not None:
        return build_by_id(catalog, build_id)

    row = latest_build(catalog)
    if row is not None:
        return row

    try:
        bid = latest_common_build_id(catalog, ENGINE_TABLES)
        snaps = pin(catalog, needed_tables, bid)
        return BuildRow(
            data_build_id=bid,
            finished_at=dt.datetime.now(dt.timezone.utc),
            snapshot_ids=snaps,
            ready_through={},
            endpoint_watermark={},
        )
    except (ValueError, NoSuchTableError, AttributeError, KeyError):
        raise ValueError("No build found in curated_build_log")


_REPO_ROOT = Path(__file__).resolve().parents[2]
_FIELDS_DIR = _REPO_ROOT / "configs" / "fields"
_FIELD_GRAINS: dict[str, str] | None = None
_FIELD_MART_COLUMNS: dict[str, str] | None = None
_FIELD_BASIS: dict[str, tuple[int, int]] | None = None
_FIELD_MARTS: dict[str, str] | None = None


def _load_field_metadata() -> None:
    global _FIELD_GRAINS, _FIELD_MART_COLUMNS, _FIELD_BASIS, _FIELD_MARTS
    grains: dict[str, str] = {}
    mart_cols: dict[str, str] = {}
    bases: dict[str, tuple[int, int]] = {}
    marts: dict[str, str] = {}
    for yaml_path in _FIELDS_DIR.glob("*.yaml"):
        doc = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
        for entry in doc.get("fields", []):
            name = entry.get("name")
            grain = entry.get("grain", "symbol_daily")
            mart_col = entry.get("mart_column", name)
            mart = entry.get("mart")
            if name:
                grains[name] = grain
                mart_cols[name] = mart_col or name
                if mart:
                    marts[name] = mart
                basis = entry.get("basis") or {}
                bases[name] = (int(basis.get("price", 0)), int(basis.get("split", 0)))
    _FIELD_GRAINS = grains
    _FIELD_MART_COLUMNS = mart_cols
    _FIELD_BASIS = bases
    _FIELD_MARTS = marts


def _load_field_grains() -> dict[str, str]:
    if _FIELD_GRAINS is None:
        _load_field_metadata()
    return _FIELD_GRAINS or {}


def _grain_of(field: str) -> str:
    global _FIELD_GRAINS
    if _FIELD_GRAINS is None:
        _load_field_metadata()
    if field not in _FIELD_GRAINS:
        raise ValueError(f"Unknown field '{field}'")
    return _FIELD_GRAINS[field]


def _mart_of(field: str) -> str:
    global _FIELD_MARTS
    if _FIELD_MARTS is None:
        _load_field_metadata()
    if _FIELD_MARTS and field in _FIELD_MARTS:
        return _FIELD_MARTS[field]
    grain = _grain_of(field)
    if grain == "macro_daily":
        return "curated_macro_daily"
    if grain == "group_daily":
        return "curated_fields_group_daily"
    return "curated_fields_price_daily"


def _mart_column_of(field: str) -> str:
    global _FIELD_MART_COLUMNS
    if _FIELD_MART_COLUMNS is None:
        _load_field_metadata()
    if field not in _FIELD_MART_COLUMNS:
        raise ValueError(f"Unknown field '{field}'")
    return _FIELD_MART_COLUMNS[field]


def _basis_of(field: str) -> tuple[int, int]:
    global _FIELD_BASIS
    if _FIELD_BASIS is None:
        _load_field_metadata()
    if field not in _FIELD_BASIS:
        raise ValueError(f"Unknown field '{field}'")
    return _FIELD_BASIS[field]


@dataclass(frozen=True)
class LoadProvenance:
    data_build_id: str
    source_snapshot_ids: dict[str, int]


def load_fields(
    catalog,
    fields: list[str],
    win_start: dt.date,
    end_date: dt.date,
    build: Any | None = None,
    *,
    build_id: str | None = None,
) -> tuple[pl.DataFrame, LoadProvenance]:
    import polars as pl
    from .basis import BASIS_PRICE_COL, BASIS_SPLIT_COL, MART_PRICE_FACTOR, MART_SPLIT_FACTOR

    price_table = ENGINE_MARTS["price"]
    macro_table = ENGINE_MARTS["macro"]

    fields_by_table: dict[str, list[str]] = {}
    for f in fields:
        mart_name = _mart_of(f)
        table_id = mart_name if mart_name.startswith("curated.") else f"curated.{mart_name}"
        fields_by_table.setdefault(table_id, []).append(f)

    tables_to_read = [price_table]
    for table_id in fields_by_table:
        if table_id not in tables_to_read:
            tables_to_read.append(table_id)

    build_obj = _resolve_build(catalog, build, build_id, tables_to_read)

    snaps = {}
    for t in tables_to_read:
        s_id = _get_table_key(build_obj.snapshot_ids, t)
        if s_id is None:
            raise ValueError(f"{t}: not present in build {build_obj.data_build_id}")
        snaps[t] = s_id

    loaded_tables = {t: catalog.load_table(t) for t in tables_to_read}

    price_fields = fields_by_table.get(price_table, [])
    price_cols = [_mart_column_of(f) for f in price_fields]

    selected_fields_by_table: dict[str, tuple[str, ...]] = {}
    for table_id in tables_to_read:
        if table_id == price_table:
            continue
        elif table_id == macro_table:
            macro_fields = fields_by_table[macro_table]
            macro_cols = [_mart_column_of(f) for f in macro_fields]
            selected_fields_by_table[macro_table] = tuple(dict.fromkeys(["date", *macro_cols]))
        else:
            t_fields = fields_by_table[table_id]
            t_cols = [_mart_column_of(f) for f in t_fields]
            selected_fields_by_table[table_id] = tuple(dict.fromkeys(["date", ENTITY_KEY, *t_cols]))

    def _scan_table(table_id: str):
        tbl = loaded_tables[table_id]
        rt = _get_table_key(build_obj.ready_through, table_id)
        tbl_end = min(end_date, rt) if rt is not None else end_date
        tbl_row_filter = And(GreaterThanOrEqual("date", win_start), LessThanOrEqual("date", tbl_end))
        if table_id == price_table:
            scan = tbl.scan(
                snapshot_id=snaps[price_table],
                row_filter=tbl_row_filter,
                selected_fields=("date", ENTITY_KEY, *dict.fromkeys([*price_cols, MART_PRICE_FACTOR, MART_SPLIT_FACTOR])),
            )
        else:
            scan = tbl.scan(
                snapshot_id=snaps[table_id],
                row_filter=tbl_row_filter,
                selected_fields=selected_fields_by_table[table_id],
            )
        return pl.from_arrow(scan.to_arrow())

    max_workers = max(1, len(tables_to_read))
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        raw_frames = dict(zip(tables_to_read, executor.map(_scan_table, tables_to_read)))

    price_select_exprs = [
        pl.col("date"),
        pl.col(ENTITY_KEY),
        *(pl.col(col).alias(f) for f, col in zip(price_fields, price_cols)),
        pl.col(MART_PRICE_FACTOR).alias(BASIS_PRICE_COL),
        pl.col(MART_SPLIT_FACTOR).alias(BASIS_SPLIT_COL),
    ]
    price_frame = raw_frames[price_table].select(price_select_exprs).sort(["date", ENTITY_KEY])

    other_symbol_frames: list[pl.DataFrame] = []
    other_symbol_tables = [t for t in tables_to_read if t != price_table and t != macro_table]
    for table_id in other_symbol_tables:
        t_fields = fields_by_table[table_id]
        t_cols = [_mart_column_of(f) for f in t_fields]
        t_select_exprs = [
            pl.col("date"),
            pl.col(ENTITY_KEY),
            *(pl.col(col).alias(f) for f, col in zip(t_fields, t_cols)),
        ]
        t_frame = raw_frames[table_id].select(t_select_exprs).sort(["date", ENTITY_KEY])
        other_symbol_frames.append(t_frame)

    key_cols = ["date", ENTITY_KEY]
    price_keys = price_frame.select(key_cols)
    if other_symbol_frames:
        if all(tf.select(key_cols).equals(price_keys) for tf in other_symbol_frames):
            frame = pl.concat([price_frame, *(tf.drop(key_cols) for tf in other_symbol_frames)], how="horizontal")
        else:
            frame = price_frame
            for tf in other_symbol_frames:
                frame = frame.join(tf, on=key_cols, how="left")
    else:
        frame = price_frame

    if macro_table in fields_by_table:
        macro_fields = fields_by_table[macro_table]
        macro_cols = [_mart_column_of(f) for f in macro_fields]
        macro_select_exprs = [
            pl.col("date"),
            *(pl.col(col).alias(f) for f, col in zip(macro_fields, macro_cols)),
        ]
        macro_frame = raw_frames[macro_table].select(macro_select_exprs)
        frame = frame.join(macro_frame, on="date", how="left")

    non_macro_fields = [f for f in fields if _grain_of(f) != "macro_daily"]
    macro_fields = [f for f in fields if _grain_of(f) == "macro_daily"]
    ordered_cols = ["date", ENTITY_KEY]
    for f in non_macro_fields:
        if f not in ordered_cols:
            ordered_cols.append(f)
    ordered_cols.extend([BASIS_PRICE_COL, BASIS_SPLIT_COL])
    for f in macro_fields:
        if f not in ordered_cols:
            ordered_cols.append(f)
    frame = frame.select([pl.col(c) for c in ordered_cols])

    return frame, LoadProvenance(build_obj.data_build_id, snaps)


def load_trading_days(
    catalog,
    win_start: dt.date,
    end_date: dt.date,
    build: Any | None = None,
    *,
    build_id: str | None = None,
) -> list[dt.date]:
    dim_date_table = "curated.curated_dim_date"
    build_obj = _resolve_build(catalog, build, build_id, [dim_date_table])
    snap_id = _get_table_key(build_obj.snapshot_ids, dim_date_table)
    if snap_id is None:
        raise ValueError(f"{dim_date_table}: not present in build {build_obj.data_build_id}")

    rt = _get_table_key(build_obj.ready_through, dim_date_table)
    tbl_end = min(end_date, rt) if rt is not None else end_date

    row_filter = And(
        And(GreaterThanOrEqual("date", win_start), LessThanOrEqual("date", tbl_end)),
        EqualTo("is_trading_day", True),
    )

    scan = catalog.load_table(dim_date_table).scan(
        snapshot_id=snap_id,
        row_filter=row_filter,
        selected_fields=("date",)
    )
    import polars as pl
    df = pl.from_arrow(scan.to_arrow())
    return sorted(df["date"].unique().to_list())


def load_universe_membership(
    catalog,
    win_start: dt.date,
    end_date: dt.date,
    build: Any | None = None,
    *,
    build_id: str | None = None,
    columns: Sequence[str] = ("in_top3000",),
) -> pl.DataFrame:
    import polars as pl

    universe_table = ENGINE_MARTS["universe"]
    build_obj = _resolve_build(catalog, build, build_id, [universe_table])
    snap_id = _get_table_key(build_obj.snapshot_ids, universe_table)
    if snap_id is None:
        raise ValueError(f"{universe_table}: not present in build {build_obj.data_build_id}")

    rt = _get_table_key(build_obj.ready_through, universe_table)
    tbl_end = min(end_date, rt) if rt is not None else end_date

    row_filter = And(GreaterThanOrEqual("date", win_start),
                     LessThanOrEqual("date", tbl_end))

    selected = []
    seen = set()
    for col in ("date", ENTITY_KEY, "dollar_volume_rank", *columns):
        if col not in seen:
            seen.add(col)
            selected.append(col)

    scan = catalog.load_table(universe_table).scan(
        snapshot_id=snap_id,
        row_filter=row_filter,
        selected_fields=("date", ENTITY_KEY, *[c for c in selected if c not in ("date", ENTITY_KEY)])
    )
    df = pl.from_arrow(scan.to_arrow())
    return df.select(selected)
