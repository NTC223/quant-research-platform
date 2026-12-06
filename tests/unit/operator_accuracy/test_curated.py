from __future__ import annotations

import datetime as dt
from pathlib import Path
import polars as pl
import pytest

from operator_accuracy.datasets.curated import (
    CuratedLoad,
    freeze,
    thaw,
    curated_scenarios,
    insufficiency,
)


def _load() -> CuratedLoad:
    d = [dt.date(2024, 1, 1) + dt.timedelta(i) for i in range(30)]
    f = pl.DataFrame({
        "date": d * 2,
        "security_id": ["A"] * 30 + ["B"] * 30,
        "close": [float(i) for i in range(60)],
        "volume": [1.0] * 60,
        "sector": ["T"] * 60,
    })
    return CuratedLoad(
        frame=f,
        meta={
            "data_build_id": "b1",
            "source_snapshot_ids": {"t": 1},
            "fields": ["close", "volume"],
            "group_field": "sector",
        },
    )


def test_freeze_thaw_roundtrip(tmp_path: Path):
    l = _load()
    target_path = tmp_path / "c.parquet"
    freeze(l, target_path)
    r = thaw(target_path)
    assert r.frame.equals(l.frame)
    assert r.meta["data_build_id"] == "b1"
    assert r.meta["fields"] == ["close", "volume"]


def test_scenarios_one_per_field_canonical():
    sc = curated_scenarios(_load())
    assert [n for n, _ in sc] == ["curated:close", "curated:volume"]
    p = dict(sc)["curated:close"]
    assert p.col("y").tolist()[:2] == [1.0, 1.0]
    assert set(p.frame["g"].to_list()) == {"T"}


def test_insufficiency_rules():
    p = dict(curated_scenarios(_load()))["curated:close"]
    assert insufficiency("time_series", {"d": 5}, p) is None
    assert "cần ≥ 70" in (insufficiency("time_series", {"d": 60}, p) or "")
    assert "3 mã" in (insufficiency("cross_sectional", {}, p) or "")
    assert insufficiency("group", {}, p) is None


def test_curated_scenarios_no_group_field():
    d = [dt.date(2024, 1, 1) + dt.timedelta(i) for i in range(10)]
    f = pl.DataFrame({
        "date": d,
        "security_id": ["A"] * 10,
        "close": [float(i) for i in range(10)],
    })
    l = CuratedLoad(
        frame=f,
        meta={
            "data_build_id": "b1",
            "source_snapshot_ids": {"t": 1},
            "fields": ["close"],
            "group_field": None,
        },
    )
    sc = curated_scenarios(l)
    assert len(sc) == 1
    p = sc[0][1]
    g_list = p.frame["g"].to_list()
    assert len(g_list) == 10
    assert set(g_list) == {"ALL"}


def test_thaw_reads_a_frame_frozen_before_the_key_change(tmp_path) -> None:
    import datetime as dt
    import json

    import polars as pl

    from alpha_engine import ENTITY_KEY
    from operator_accuracy.datasets.curated import thaw

    path = tmp_path / "old.parquet"
    pl.DataFrame({"date": [dt.date(2024, 1, 2)], "symbol": ["AAPL"], "close": [1.0]}).write_parquet(path)
    path.with_suffix(".json").write_text(json.dumps({"fields": ["close"], "group_field": None}), encoding="utf-8")

    load = thaw(path)
    assert ENTITY_KEY in load.frame.columns
    assert "symbol" not in load.frame.columns
    assert load.frame[ENTITY_KEY].to_list() == ["AAPL"]

