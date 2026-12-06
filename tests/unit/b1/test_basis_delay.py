import sys
from pathlib import Path

import polars as pl

from alpha_engine import BASIS_PRICE_COL, BASIS_SPLIT_COL, evaluate_artifact
from app.services.universe_mask import apply_data_delay, prepare_grid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "alpha_engine"))
import test_asof_evaluator as asof  # noqa: E402


def _per_security_shift(frame: pl.DataFrame, col: str) -> list:
    return (frame.sort(["security_id", "date"])
            .select(pl.col(col).shift(1).over("security_id"))[col].to_list())


def test_delay_shifts_both_factor_columns_per_security():
    grid = asof.ENGINE
    fields = ["close", "vwap", "returns"]
    out = apply_data_delay(grid, [*fields, BASIS_PRICE_COL, BASIS_SPLIT_COL], 1).sort(["security_id", "date"])
    for col in (*fields, BASIS_PRICE_COL, BASIS_SPLIT_COL):
        assert out[col].to_list() == _per_security_shift(grid, col), col
    unshifted = apply_data_delay(grid, fields, 1).sort(["security_id", "date"])
    assert unshifted[BASIS_PRICE_COL].to_list() == grid.sort(["security_id", "date"])[BASIS_PRICE_COL].to_list()


def test_prepare_delay_evaluate_chain_matches_delay0_of_previous_day():
    art = asof._compile("close > 60")
    fields = ["close", "returns", "vwap"]
    base = prepare_grid(asof.ENGINE, pl.DataFrame(), fields, False, mask_col="in_top3000")
    v0 = evaluate_artifact(art, base)
    delayed = apply_data_delay(base, [*fields, BASIS_PRICE_COL, BASIS_SPLIT_COL], 1)
    v1 = evaluate_artifact(art, delayed)
    out_id = art["dag"]["outputs"]["alpha.final"]
    want = _per_security_shift(v0, out_id)
    got = v1.sort(["security_id", "date"])[out_id].to_list()
    assert got == want
    assert sum(x is not None for x in got) > 0
    a = v1.filter(pl.col("security_id") == "A").sort("date")
    assert a[out_id][10] == 1.0
