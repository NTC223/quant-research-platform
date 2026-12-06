from __future__ import annotations

import datetime as dt
import json
import math
import os
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from alpha_dsl.registry import OperatorRegistry
from alpha_engine.polars_ops import POLARS_OPERATORS

try:
    from tests.unit.alpha_engine.test_operator_semantics_guard import build_operator_args
except ImportError:
    from test_operator_semantics_guard import build_operator_args


GOLDEN_PATH = Path(__file__).parent / "operator_parity_golden.json"


@pytest.fixture(scope="module")
def dataset() -> pl.DataFrame:
    dates = [dt.date(2026, 1, 5) + dt.timedelta(days=i) for i in range(6)]
    symbols = ["AAPL", "MSFT", "GOOG", "AMZN"]
    rng = np.random.default_rng(42)
    choices = [-5.0, -1.0, 0.0, 2.0, 4.0, 10.0, None]
    c_matrix = [
        [1.0, -1.0, 1.0, -1.0],
        [-1.0, 1.0, -1.0, 1.0],
        [2.5, 2.5, None, 0.0],
        [0.0, 0.0, 2.5, 2.5],
        [1.0, -0.5, 1.0, -0.5],
        [-0.5, 1.0, -0.5, 1.0],
    ]
    c2_matrix = [
        [1.0, 2.5, 0.0, -1.0],
        [2.5, 0.0, 1.0, -0.5],
        [-1.0, 1.0, 2.5, 0.0],
        [1.0, -1.0, -0.5, 1.0],
        [0.0, -0.5, None, 2.5],
        [2.5, 1.0, 2.5, -1.0],
    ]
    rows = []
    for di, d in enumerate(dates):
        for si, s in enumerate(symbols):
            v = rng.choice(choices)
            rows.append({"date": d, "security_id": s,
                         "x": float(v) if v is not None else None,
                         "y": float(rng.choice(choices) or 1.0),
                         "g": "Tech" if s in ("AAPL", "MSFT") else "Other",
                         "in_universe": s != "AMZN",
                         "c": c_matrix[di][si],
                         "c2": c2_matrix[di][si]})
    def block(day, xs, gs):
        for s, x, g in zip(symbols, xs, gs):
            rows.append({"date": day, "security_id": s, "x": x, "y": 1.0,
                         "g": g, "in_universe": True,
                         "c": 1.0, "c2": 1.0})
    block(dt.date(2026, 1, 20), [0.0, 0.0, 0.0, 0.0], ["Tech"] * 4)
    block(dt.date(2026, 1, 21), [None] * 4, ["Tech"] * 4)
    block(dt.date(2026, 1, 22), [1.0, 2.0, 3.0, 4.0], ["Solo", "M", "M", "M"])
    block(dt.date(2026, 1, 23), [7.0, 7.0, 7.0, 7.0], ["Tech"] * 4)
    block(dt.date(2026, 1, 24), [7.0, 7.0, 7.0, 7.0], ["Tech"] * 4)
    return pl.DataFrame(rows).sort(["security_id", "date"])


def _to_wide(df: pl.DataFrame, column: str) -> pl.DataFrame:
    return df.pivot(on="security_id", index="date", values=column).sort("date")


def _get_dataset() -> pl.DataFrame:
    fn = getattr(dataset, "__wrapped__", dataset)
    return fn()


def _snap(value) -> float | None:
    if value is None:
        return None
    f = float(value)
    return None if (math.isnan(f) or math.isinf(f)) else round(f, 10)


def compute_operator_snapshot(name: str, ds: pl.DataFrame) -> list[list[float | None]]:
    _, tall_frame, tall_args = build_operator_args(name, ds)
    res = tall_frame.with_columns(POLARS_OPERATORS[name](*tall_args).alias("__r"))
    wide = _to_wide(res, "__r")
    data_cols = [c for c in wide.columns if c != "date"]
    return [
        [_snap(v) for v in row]
        for row in wide.select(data_cols).to_numpy()
    ]


def compute_all_snapshots(ds: pl.DataFrame) -> dict[str, list[list[float | None]]]:
    registry = OperatorRegistry()
    return {name: compute_operator_snapshot(name, ds) for name in sorted(registry.names())}


def regenerate_golden(ds: pl.DataFrame | None = None) -> None:
    if ds is None:
        ds = _get_dataset()
    snapshots = compute_all_snapshots(ds)
    GOLDEN_PATH.write_text(json.dumps(snapshots, indent=2, sort_keys=True) + "\n")


@pytest.fixture(scope="session", autouse=True)
def _maybe_write_golden():
    if os.environ.get("PYTEST_WRITE_GOLDEN") == "1":
        regenerate_golden()


def test_every_registered_operator_has_golden_entry():
    assert GOLDEN_PATH.exists(), (
        f"{GOLDEN_PATH} chưa tồn tại. Chụp golden: "
        "PYTEST_WRITE_GOLDEN=1 python -m pytest tests/unit/alpha_engine/test_operator_regression_golden.py"
    )
    golden = json.loads(GOLDEN_PATH.read_text())
    registry_names = set(OperatorRegistry().names())
    golden_names = set(golden.keys())
    missing = registry_names - golden_names
    extra = golden_names - registry_names
    assert not missing, f"Golden thiếu operator: {sorted(missing)}"
    assert not extra, f"Golden thừa operator không có trong registry: {sorted(extra)}"


@pytest.mark.parametrize("name", sorted(OperatorRegistry().names()))
def test_operator_regression_matches_golden(name: str, dataset: pl.DataFrame):
    assert GOLDEN_PATH.exists(), (
        f"{GOLDEN_PATH} chưa tồn tại. Chụp golden: "
        "PYTEST_WRITE_GOLDEN=1 python -m pytest tests/unit/alpha_engine/test_operator_regression_golden.py"
    )
    golden = json.loads(GOLDEN_PATH.read_text())
    assert name in golden, f"Operator '{name}' chưa có trong golden H3."

    actual = compute_operator_snapshot(name, dataset)
    expected = golden[name]
    assert actual == expected, (
        f"{name}: Output Polars lệch so với golden H3 đã đóng băng. "
        "Đây là hàng rào chống hồi quy. Nếu thay đổi là có chủ ý và đã được H1 chứng nhận, "
        "chụp lại golden bằng: PYTEST_WRITE_GOLDEN=1 python -m pytest tests/unit/alpha_engine/test_operator_regression_golden.py"
    )


if __name__ == "__main__":
    regenerate_golden()
