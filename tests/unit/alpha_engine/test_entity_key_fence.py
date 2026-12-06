import ast
import datetime as dt
from pathlib import Path

import polars as pl
import pytest

from alpha_engine import ENTITY_KEY
from alpha_engine.grid import build_grid
from alpha_engine.polars_ops import POLARS_OPERATORS

ROOT = Path(__file__).resolve().parents[3]

FENCED = [
    "packages/alpha_engine",
    "packages/operator_accuracy",
    "apps/worker/app",
]
ALLOWED: dict[str, int] = {
    "packages/operator_accuracy/sources/brain_src.py": 1,
    "packages/operator_accuracy/datasets/curated.py": 2,
}


def _symbol_literals(path: Path) -> int:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return sum(
        1 for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and node.value == "symbol"
    )


def test_entity_key_is_security_id() -> None:
    assert ENTITY_KEY == "security_id"


@pytest.mark.parametrize("folder", FENCED)
def test_no_code_uses_the_display_symbol_as_a_key(folder: str) -> None:
    offenders = {}
    for path in sorted((ROOT / folder).rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        count = _symbol_literals(path)
        if count != ALLOWED.get(rel, 0):
            offenders[rel] = count
    assert not offenders, offenders


def test_reader_selects_the_entity_key_not_the_display_symbol() -> None:
    source = (ROOT / "packages/alpha_engine/iceberg_reader.py").read_text(encoding="utf-8")
    assert source.count('selected_fields=("date", ENTITY_KEY,') == 2


def test_grid_is_keyed_by_the_entity_key() -> None:
    days = [dt.date(2024, 1, 2), dt.date(2024, 1, 3)]
    frame = pl.DataFrame({ENTITY_KEY: ["S1"], "date": [days[0]], "close": [10.0]})
    grid = build_grid(days, ["S1", "S2"], frame)
    assert grid.columns[:2] == [ENTITY_KEY, "date"]
    assert grid.height == 4
    assert grid.filter(pl.col(ENTITY_KEY) == "S2")["close"].null_count() == 2


def test_rolling_window_does_not_cross_two_securities_that_share_a_label() -> None:
    days = [dt.date(2024, 1, 2), dt.date(2024, 1, 3)]
    frame = pl.DataFrame({
        ENTITY_KEY: ["S1", "S1", "S2", "S2"],
        "symbol": ["XYZ", "XYZ", "XYZ", "XYZ"],
        "date": days + days,
        "x": [1.0, 2.0, 10.0, 20.0],
    })
    out = frame.with_columns(POLARS_OPERATORS["ts_sum"](pl.col("x"), 2).alias("y"))
    assert out["y"].to_list() == [None, 3.0, None, 30.0]
