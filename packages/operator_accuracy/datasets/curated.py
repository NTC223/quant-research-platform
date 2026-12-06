from __future__ import annotations

from dataclasses import dataclass
import datetime as dt
import json
from pathlib import Path
from typing import Sequence

import numpy as np
import polars as pl

from alpha_engine.entity import ENTITY_KEY
from operator_accuracy.panel import Panel, make_panel

DEFAULT_NUMERIC_FIELDS: tuple[str, ...] = (
    "close", "volume", "returns", "cap", "open", "high", "low", "vwap"
)
DEFAULT_GROUP_FIELD: str = "sector"


@dataclass
class CuratedLoad:
    frame: pl.DataFrame
    meta: dict


def load_curated(
    catalog=None,
    fields: Sequence[str] | None = None,
    group_field: str | None = None,
    build_id: str | None = None,
    start: dt.date | None = None,
    end: dt.date | None = None,
) -> CuratedLoad:
    from alpha_engine.iceberg_reader import (
        ENGINE_TABLES,
        _get_table_key,
        load_fields,
        load_universe_membership,
    )
    from pipelines.modeling.build_log import latest_build, build_by_id

    if catalog is None:
        from pyiceberg.catalog import load_catalog
        catalog = load_catalog("default")

    if build_id is not None:
        build = build_by_id(catalog, build_id)
    else:
        build = latest_build(catalog)

    main_table = catalog.load_table(ENGINE_TABLES[0])
    table_cols = {f.name for f in main_table.schema().fields}

    req_fields = list(fields or DEFAULT_NUMERIC_FIELDS)
    present_fields = [f for f in req_fields if f in table_cols]

    group_col = group_field or DEFAULT_GROUP_FIELD
    has_group = group_col in table_cols

    fields_to_load = list(present_fields)
    if has_group:
        fields_to_load.append(group_col)

    if start is None or end is None:
        snap_id = _get_table_key(build.snapshot_ids, ENGINE_TABLES[0]) if build else None
        scan_date = main_table.scan(
            snapshot_id=snap_id,
            selected_fields=("date",),
        )
        dates_df = pl.from_arrow(scan_date.to_arrow())
        start = start or dates_df["date"].min()
        end = end or dates_df["date"].max()

    frame, prov = load_fields(catalog, fields_to_load, start, end, build=build)

    try:
        univ = load_universe_membership(catalog, start, end, build=build, columns=("in_top3000",))
        if "in_top3000" in univ.columns:
            frame = frame.join(
                univ.select(["date", ENTITY_KEY, "in_top3000"]),
                on=["date", ENTITY_KEY],
                how="left",
            )
    except Exception:
        pass

    meta = {
        "data_build_id": prov.data_build_id,
        "source_snapshot_ids": prov.source_snapshot_ids,
        "fields": present_fields,
        "group_field": group_col if has_group else None,
        "loaded_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    return CuratedLoad(frame=frame, meta=meta)


def freeze(load: CuratedLoad, path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    load.frame.write_parquet(path)
    meta_path = path.with_suffix(".json")
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(load.meta, f, indent=2, default=str)


def thaw(path: Path) -> CuratedLoad:
    path = Path(path)
    frame = pl.read_parquet(path)
    old_key = "symbol"
    if ENTITY_KEY not in frame.columns and old_key in frame.columns:
        frame = frame.rename({old_key: ENTITY_KEY})
    meta_path = path.with_suffix(".json")
    with open(meta_path, "r", encoding="utf-8") as f:
        meta = json.load(f)
    return CuratedLoad(frame=frame, meta=meta)


def curated_scenarios(load: CuratedLoad) -> list[tuple[str, Panel]]:
    fields = [f for f in load.meta.get("fields", []) if f in load.frame.columns]
    if not fields:
        exclude = {"date", ENTITY_KEY, "symbol", load.meta.get("group_field"), "in_top3000", "in_universe"}
        fields = [c for c in load.frame.columns if c not in exclude]

    group_col = load.meta.get("group_field")
    has_group = group_col is not None and group_col in load.frame.columns

    n_fields = len(fields)
    scenarios: list[tuple[str, Panel]] = []

    for i, f in enumerate(fields):
        next_f = fields[(i + 1) % n_fields] if n_fields > 1 else f
        cols: dict[str, pl.Series | pl.Expr] = {
            "date": load.frame["date"],
            ENTITY_KEY: load.frame[ENTITY_KEY],
            "x": load.frame[f],
            "y": load.frame[next_f],
            "g": load.frame[group_col] if has_group else pl.repeat("ALL", n=len(load.frame), dtype=pl.String, eager=True).alias("g"),
        }
        if "in_top3000" in load.frame.columns:
            cols["in_universe"] = load.frame["in_top3000"].cast(pl.Boolean).fill_null(False)
        elif "in_universe" in load.frame.columns:
            cols["in_universe"] = load.frame["in_universe"].cast(pl.Boolean).fill_null(False)
            
        panel_df = pl.DataFrame(cols)
        scenarios.append((f"curated:{f}", make_panel(panel_df)))

    return scenarios


def insufficiency(case_kind: str, params: dict, panel: Panel) -> str | None:
    if case_kind == "time_series":
        d = int(params.get("d", 1))
        req = d + 10
        by_sym = panel.by_symbol()
        max_valid = max((int(np.sum(~np.isnan(panel.col("x")[idx]))) for idx in by_sym), default=0)
        if max_valid < req:
            return f"time_series cần ≥ {req} giá trị/mã, tối đa {max_valid} (n_symbols={len(by_sym)})"
        return None

    if case_kind in ("cross_sectional", "elementwise"):
        by_dt = panel.by_date()
        max_valid_symbols = max((int(np.sum(~np.isnan(panel.col("x")[idx]))) for idx in by_dt), default=0)
        if max_valid_symbols < 3:
            return f"cross_sectional / elementwise cần ≥ 3 mã có x hợp lệ trên ít nhất 1 ngày, tối đa {max_valid_symbols} (n_symbols={len(panel.by_symbol())})"
        return None

    if case_kind == "group":
        by_dt = panel.by_date()
        max_group_members = 0
        for idx in by_dt:
            sub = panel.frame[idx]
            counts = sub.group_by("g").len()["len"].to_list()
            if counts:
                max_group_members = max(max_group_members, max(counts))
        if max_group_members < 2:
            return f"group cần ≥ 1 nhóm có ≥ 2 thành viên trên ít nhất 1 ngày, tối đa {max_group_members}"
        return None

    return None
