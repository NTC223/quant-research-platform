import polars as pl
import pytest

from alpha_engine import BASIS_PRICE_COL, BASIS_SPLIT_COL, to_hat
from app.services.universe_mask import PNL_EXEC_COL, prepare_grid


def test_close_vwap_ratio_identity():
    df = pl.DataFrame({
        "returns": [0.01, -0.02, 0.005, 0.03],
        "raw_close": [100.0, 50.0, 25.0, 10.0],
        "raw_vwap": [99.5, 50.5, 24.8, 10.1],
        "k": [1.0, 0.5, 2.0, 0.25],
    }).with_columns(
        close=pl.col("raw_close") * pl.col("k"),
        vwap=pl.col("raw_vwap") * pl.col("k"),
    )

    result = prepare_grid(
        grid=df,
        membership=pl.DataFrame(),
        field_names=[],
        pasteurize_on=False,
        mask_col="in_top3000",
    )

    expected = (df["raw_close"] / df["raw_vwap"] - 1.0).to_list()
    actual = result[PNL_EXEC_COL].to_list()
    for exp, act in zip(expected, actual):
        assert abs(act - exp) < 1e-12, f"Chênh lệch tỷ số vượt sai số máy: act={act}, exp={exp}"

    df_null = pl.DataFrame({
        "returns": [0.01, 0.02],
        "close": [100.0, 50.0],
        "vwap": [0.0, float("nan")],
    })
    result_null = prepare_grid(
        grid=df_null,
        membership=pl.DataFrame(),
        field_names=[],
        pasteurize_on=False,
        mask_col="in_top3000",
    )
    for val in result_null[PNL_EXEC_COL].to_list():
        assert val is None


def test_prepare_grid_pnl_exec_null_on_zero_or_nan_vwap():
    df_null = pl.DataFrame({
        "returns": [0.01, 0.02],
        "close": [100.0, 50.0],
        "vwap": [0.0, float("nan")],
    })
    result_null = prepare_grid(
        grid=df_null,
        membership=pl.DataFrame(),
        field_names=[],
        pasteurize_on=False,
        mask_col="in_top3000",
    )
    for val in result_null[PNL_EXEC_COL].to_list():
        assert val is None


def test_close_vwap_ratio_identity_with_per_row_factor_on_both_columns():
    df = pl.DataFrame({
        "returns": [0.01, -0.02, 0.005, 0.03],
        "raw_close": [100.0, 50.0, 25.0, 10.0],
        "raw_vwap": [99.5, 50.5, 24.8, 10.1],
        BASIS_PRICE_COL: [1.0, 2.0, 0.5, 4.0],
        BASIS_SPLIT_COL: [1.0, 2.0, 0.5, 1.0],
    }).with_columns(
        close=to_hat(pl.col("raw_close"), 1, 0),
        vwap=to_hat(pl.col("raw_vwap"), 1, 0),
    )
    assert df["close"].to_list() != df["raw_close"].to_list()
    result = prepare_grid(grid=df, membership=pl.DataFrame(), field_names=[], pasteurize_on=False, mask_col="in_top3000")
    expected = (df["raw_close"] / df["raw_vwap"] - 1.0).to_list()
    for exp, act in zip(expected, result[PNL_EXEC_COL].to_list()):
        assert abs(act - exp) < 1e-12

