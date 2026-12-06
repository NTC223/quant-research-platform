from __future__ import annotations

import datetime as dt
import polars as pl
import pytest

from alpha_engine.polars_operators import POLARS_OPERATORS
from apps.worker.app.services.universe_mask import (
    PNL_EXEC_COL,
    PNL_RETURNS_COL,
    apply_data_delay,
    apply_mask,
    prepare_grid,
    restrict_to_universe,
)

D0 = dt.date(2026, 1, 2)
D1 = dt.date(2026, 1, 5)


def test_out_of_universe_cells_become_null() -> None:
    frame = pl.DataFrame({"date": [D0] * 3, "security_id": list("ABC"), "close": [1.0, 2.0, 3.0]})
    memb = pl.DataFrame({
        "date": [D0] * 3,
        "security_id": list("ABC"),
        "in_top3000": [True, False, True],
    })
    out = apply_mask(frame, memb, ["close"], mask_col="in_top3000")
    assert out["close"].to_list() == [1.0, None, 3.0]


def test_membership_varies_by_day() -> None:
    frame = pl.DataFrame({"date": [D0, D1], "security_id": ["A", "A"], "close": [1.0, 2.0]})
    memb = pl.DataFrame({"date": [D0, D1], "security_id": ["A", "A"], "in_top3000": [True, False]})
    out = apply_mask(frame, memb, ["close"], mask_col="in_top3000").sort("date")
    assert out["close"].to_list() == [1.0, None]


def test_rank_after_mask_differs_from_rank_before() -> None:
    frame = pl.DataFrame({"date": [D0] * 3, "security_id": list("ABC"), "close": [1.0, 2.0, 3.0]})
    memb = pl.DataFrame({
        "date": [D0] * 3,
        "security_id": list("ABC"),
        "in_top3000": [True, True, False],
    })
    masked = apply_mask(frame, memb, ["close"], mask_col="in_top3000")
    r_masked = masked.with_columns(POLARS_OPERATORS["rank"](pl.col("close")).alias("r"))
    r_raw = frame.with_columns(POLARS_OPERATORS["rank"](pl.col("close")).alias("r"))
    assert r_masked["r"].to_list()[:2] == pytest.approx([0.0, 1.0])
    assert r_raw["r"].to_list()[:2] == pytest.approx([0.0, 0.5])


def _two_names():
    frame = pl.DataFrame({
        "date": [D0, D0], "security_id": ["A", "B"],
        "close": [1.0, 2.0], "returns": [0.01, 0.05],
    })
    memb = pl.DataFrame({"date": [D0, D0], "security_id": ["A", "B"], "in_top3000": [True, False]})
    return frame, memb


def test_prepare_grid_pasteurizes_returns_but_keeps_real_returns_for_pnl() -> None:
    frame, memb = _two_names()
    out = prepare_grid(frame, memb, ["close", "returns"], pasteurize_on=True, mask_col="in_top3000").sort("security_id")
    assert out["returns"].to_list() == [0.01, None]
    assert out["close"].to_list() == [1.0, None]
    assert out[PNL_RETURNS_COL].to_list() == [0.01, 0.05]


def test_prepare_grid_with_pasteurize_off_masks_nothing() -> None:
    frame, memb = _two_names()
    out = prepare_grid(frame, memb, ["close", "returns"], pasteurize_on=False, mask_col="in_top3000").sort("security_id")
    assert out["returns"].to_list() == [0.01, 0.05]
    assert out[PNL_RETURNS_COL].to_list() == [0.01, 0.05]


def test_prepare_grid_requires_returns() -> None:
    frame, memb = _two_names()
    with pytest.raises(ValueError, match="returns"):
        prepare_grid(frame.drop("returns"), memb, ["close"], pasteurize_on=True, mask_col="in_top3000")


def test_restrict_to_universe_nulls_signal_outside_universe() -> None:
    frame, memb = _two_names()
    out = restrict_to_universe(frame.with_columns(pl.lit(1.0).alias("signal")), memb, ["signal"], mask_col="in_top3000").sort("security_id")
    assert out["signal"].to_list() == [1.0, None]
    assert out["returns"].to_list() == [0.01, 0.05]


D2 = dt.date(2026, 1, 6)


def test_apply_data_delay_shifts_fields_but_not_pnl_returns() -> None:
    frame = pl.DataFrame({
        "date": [D0, D1, D2], "security_id": ["A"] * 3,
        "close": [1.0, 2.0, 3.0], "returns": [0.1, 0.2, 0.3], PNL_RETURNS_COL: [0.1, 0.2, 0.3],
    })
    out = apply_data_delay(frame, ["close", "returns"], 1)
    assert out["close"].to_list() == [None, 1.0, 2.0]
    assert out["returns"].to_list() == [None, 0.1, 0.2]
    assert out[PNL_RETURNS_COL].to_list() == [0.1, 0.2, 0.3]


def test_apply_data_delay_is_per_security_and_order_safe() -> None:
    frame = pl.DataFrame({
        "date": [D1, D0, D1, D0], "security_id": ["A", "B", "B", "A"], "close": [2.0, 10.0, 20.0, 1.0],
    })
    out = apply_data_delay(frame, ["close"], 1)
    assert out.select(["date", "security_id"]).equals(frame.select(["date", "security_id"]))
    got = {(d, s): c for d, s, c in out.select(["date", "security_id", "close"]).iter_rows()}
    assert got == {(D1, "A"): 1.0, (D0, "B"): None, (D1, "B"): 10.0, (D0, "A"): None}


def test_apply_data_delay_zero_is_identity_and_negative_is_rejected() -> None:
    frame = pl.DataFrame({"date": [D0, D1], "security_id": ["A", "A"], "close": [1.0, 2.0]})
    assert apply_data_delay(frame, ["close"], 0).equals(frame)
    with pytest.raises(ValueError, match="delay"):
        apply_data_delay(frame, ["close"], -1)


def test_prepare_grid_creates_pnl_exec_col_when_close_and_vwap_present():
    frame = pl.DataFrame({
        "date": [D0, D0, D0],
        "security_id": ["A", "B", "C"],
        "close": [102.0, 100.0, 50.0],
        "vwap": [100.0, 0.0, None],
        "returns": [0.01, 0.02, 0.03],
    })
    memb = pl.DataFrame({
        "date": [D0, D0, D0],
        "security_id": ["A", "B", "C"],
        "in_top3000": [True, True, True],
    })
    out = prepare_grid(frame, memb, ["close", "vwap", "returns"], pasteurize_on=False, mask_col="in_top3000")
    assert PNL_EXEC_COL in out.columns
    assert out.filter(pl.col("security_id") == "A")[PNL_EXEC_COL].item() == pytest.approx(0.02)
    assert out.filter(pl.col("security_id") == "B")[PNL_EXEC_COL].item() is None
    assert out.filter(pl.col("security_id") == "C")[PNL_EXEC_COL].item() is None


def test_prepare_grid_pnl_exec_is_null_for_nan_prices():
    frame = pl.DataFrame({
        "date": [D0, D0],
        "security_id": ["A", "B"],
        "close": [float("nan"), 100.0],
        "vwap": [100.0, float("nan")],
        "returns": [0.01, 0.02],
    })
    memb = pl.DataFrame({"date": [D0, D0], "security_id": ["A", "B"], "in_top3000": [True, True]})
    out = prepare_grid(frame, memb, ["returns"], pasteurize_on=False, mask_col="in_top3000")
    assert out[PNL_EXEC_COL].to_list() == [None, None]


def test_prepare_grid_does_not_create_pnl_exec_when_close_or_vwap_missing():
    frame = pl.DataFrame({
        "date": [D0],
        "security_id": ["A"],
        "returns": [0.01],
    })
    memb = pl.DataFrame({
        "date": [D0],
        "security_id": ["A"],
        "in_top3000": [True],
    })
    out = prepare_grid(frame, memb, ["returns"], pasteurize_on=False, mask_col="in_top3000")
    assert PNL_EXEC_COL not in out.columns


def test_apply_data_delay_does_not_shift_pnl_exec_col():
    frame = pl.DataFrame({
        "date": [D0, D1, D2],
        "security_id": ["A"] * 3,
        "close": [1.0, 2.0, 3.0],
        "returns": [0.1, 0.2, 0.3],
        PNL_RETURNS_COL: [0.1, 0.2, 0.3],
        PNL_EXEC_COL: [0.01, 0.02, 0.03],
    })
    out = apply_data_delay(frame, ["close", "returns", PNL_EXEC_COL], 1)
    assert out["close"].to_list() == [None, 1.0, 2.0]
    assert out[PNL_EXEC_COL].to_list() == [0.01, 0.02, 0.03]


D_TASK9 = dt.date(2024, 1, 2)
GRID_TASK9 = pl.DataFrame({
    "date": [D_TASK9, D_TASK9, D_TASK9],
    "security_id": ["A", "B", "C"],
    "returns": [0.01, 0.02, 0.03],
    "x": [1.0, 2.0, 3.0],
})
MEMB_TASK9 = pl.DataFrame({
    "date": [D_TASK9, D_TASK9, D_TASK9],
    "security_id": ["A", "B", "C"],
    "dollar_volume_rank": [1, 2, 3],
    "in_top3000": [True, True, True],
    "in_top200": [True, False, None],
})


def test_mask_col_is_required():
    with pytest.raises(TypeError):
        apply_mask(GRID_TASK9, MEMB_TASK9, ["x"])
    with pytest.raises(TypeError):
        prepare_grid(GRID_TASK9, MEMB_TASK9, ["returns", "x"], True)
    with pytest.raises(TypeError):
        restrict_to_universe(GRID_TASK9, MEMB_TASK9, ["x"])


def test_different_baskets_produce_different_results_on_same_grid():
    out_3000 = prepare_grid(GRID_TASK9, MEMB_TASK9, ["returns", "x"], True, mask_col="in_top3000")
    assert out_3000.sort("security_id")["x"].to_list() == [1.0, 2.0, 3.0]

    out_200 = prepare_grid(GRID_TASK9, MEMB_TASK9, ["returns", "x"], True, mask_col="in_top200")
    assert out_200.sort("security_id")["x"].to_list() == [1.0, None, None]

    assert out_3000.sort("security_id")["x"].to_list() != out_200.sort("security_id")["x"].to_list()

    sig = GRID_TASK9.select("date", "security_id", pl.col("x").alias("signal"))
    sig_3000 = restrict_to_universe(sig, MEMB_TASK9, ["signal"], mask_col="in_top3000")
    assert sig_3000.sort("security_id")["signal"].to_list() == [1.0, 2.0, 3.0]

    sig_200 = restrict_to_universe(sig, MEMB_TASK9, ["signal"], mask_col="in_top200")
    assert sig_200.sort("security_id")["signal"].to_list() == [1.0, None, None]

    assert sig_3000.sort("security_id")["signal"].to_list() != sig_200.sort("security_id")["signal"].to_list()


def test_pasteurize_masks_by_selected_basket():
    out = prepare_grid(GRID_TASK9, MEMB_TASK9, ["returns", "x"], True, mask_col="in_top200")
    assert out.sort("security_id")["x"].to_list() == [1.0, None, None]
    assert out.sort("security_id")["pnl_returns"].to_list() == [0.01, 0.02, 0.03]


def test_in_universe_column_follows_basket_even_when_pasteurize_off():
    out = prepare_grid(GRID_TASK9, MEMB_TASK9, ["returns", "x"], False, mask_col="in_top200")
    assert out.sort("security_id")["in_universe"].to_list() == [True, False, False]
    assert out.sort("security_id")["x"].to_list() == [1.0, 2.0, 3.0]


def test_restrict_uses_selected_basket():
    sig = GRID_TASK9.select("date", "security_id", pl.col("x").alias("signal"))
    out = restrict_to_universe(sig, MEMB_TASK9, ["signal"], mask_col="in_top200")
    assert out.sort("security_id")["signal"].to_list() == [1.0, None, None]


def test_pasteurize_dsl_operator_end_to_end_uses_in_universe_column():
    from pathlib import Path
    from alpha_dsl import OperatorRegistry, compile_alpha
    from alpha_dsl.yaml_catalog import load_catalog_dir
    from alpha_engine.polars_evaluator import evaluate_artifact

    art = compile_alpha(
        "rank(pasteurize(close))",
        alpha_id="p_test",
        field_catalog=load_catalog_dir(Path("configs/fields")),
        operator_registry=OperatorRegistry(),
    ).to_dict()

    from alpha_engine import BASIS_PRICE_COL, BASIS_SPLIT_COL
    grid = pl.DataFrame({
        "date": [D_TASK9, D_TASK9, D_TASK9],
        "security_id": ["A", "B", "C"],
        "returns": [0.01, 0.02, 0.03],
        "close": [10.0, 20.0, 30.0],
    }).with_columns(
        pl.lit(1.0).alias(BASIS_PRICE_COL),
        pl.lit(1.0).alias(BASIS_SPLIT_COL),
    )
    prepared = prepare_grid(grid, MEMB_TASK9, ["returns", "close"], pasteurize_on=False, mask_col="in_top200")
    assert prepared.sort("security_id")["close"].to_list() == [10.0, 20.0, 30.0]

    out = evaluate_artifact(art, prepared)
    out_col = next(iter(art["dag"]["outputs"].values()))
    res = out.sort("security_id")[out_col].to_list()
    assert res[0] is not None
    assert res[1] is None
    assert res[2] is None


