import datetime as dt
import polars as pl
import pytest

from app.pool.late_data import (
    CRITICAL,
    fill_after_ready,
    filled_report,
    missing_critical,
)
from app.services.universe_mask import (
    PNL_EXEC_COL,
    apply_data_delay,
    prepare_grid,
)


def test_missing_price_is_critical() -> None:
    d = dt.date(2026, 10, 20)
    assert CRITICAL == frozenset({"price", "universe", "group"})

    full_critical = {"price": d, "universe": d, "group": d}
    assert missing_critical(full_critical, d) == set()

    missing_p = {"price": dt.date(2026, 10, 19), "universe": d, "group": d}
    assert missing_critical(missing_p, d) == {"price"}

    missing_u = {"price": d, "universe": dt.date(2026, 10, 19), "group": d}
    assert missing_critical(missing_u, d) == {"universe"}

    missing_g = {"price": d, "universe": d, "group": dt.date(2026, 10, 19)}
    assert missing_critical(missing_g, d) == {"group"}

    missing_v = {"price": d, "universe": d, "group": d, "vwap": dt.date(2026, 10, 19)}
    assert missing_critical(missing_v, d) == set()

    assert missing_critical({}, d) == {"price", "universe", "group"}


def test_fill_only_after_ready_through() -> None:
    d1 = dt.date(2026, 10, 15)
    d2 = dt.date(2026, 10, 16)
    d3 = dt.date(2026, 10, 17)
    d4 = dt.date(2026, 10, 18)

    df = pl.DataFrame({
        "date": [d1, d2, d3, d4, d1, d2, d3, d4],
        "security_id": ["A", "A", "A", "A", "B", "B", "B", "B"],
        "fundamental_pe": [10.0, 12.0, None, None, None, 20.0, None, None],
        "macro_gdp": [100.0, 101.0, 102.0, 103.0, 100.0, 101.0, 102.0, 103.0],
    })

    rt_by_field = {
        "fundamental_pe": d2,
        "macro_gdp": d4,
    }

    out = fill_after_ready(df, ["fundamental_pe", "macro_gdp"], rt_by_field)

    sec_a = out.filter(pl.col("security_id") == "A").sort("date")
    assert sec_a["fundamental_pe"].to_list() == [10.0, 12.0, 12.0, 12.0]

    sec_b = out.filter(pl.col("security_id") == "B").sort("date")
    assert sec_b["fundamental_pe"].to_list() == [None, 20.0, 20.0, 20.0]

    assert out["macro_gdp"].to_list() == df["macro_gdp"].to_list()

    report_alpha = filled_report(
        out,
        ["fundamental_pe", "macro_gdp"],
        rt_by_field,
        alpha_fields={"alpha_pe": ["fundamental_pe"], "alpha_macro": ["macro_gdp"]},
    )
    assert report_alpha == {"alpha_pe": {"fundamental_pe": 2}}

    report_field = filled_report(out, ["fundamental_pe", "macro_gdp"], rt_by_field)
    assert report_field["fundamental_pe"]["days"] == 2


def test_vwap_not_filled_into_exec() -> None:
    d_prev = dt.date(2026, 10, 19)
    d_curr = dt.date(2026, 10, 20)

    grid = pl.DataFrame({
        "date": [d_prev, d_curr],
        "security_id": ["A", "A"],
        "close": [105.0, 110.0],
        "vwap": [100.0, None],
        "returns": [0.01, 0.02],
    })
    membership = pl.DataFrame({
        "date": [d_prev, d_curr],
        "security_id": ["A", "A"],
        "in_top3000": [True, True],
    })

    prepared = prepare_grid(
        grid,
        membership,
        ["close", "vwap", "returns"],
        pasteurize_on=False,
        mask_col="in_top3000",
        ready_through={"vwap": d_prev},
    )

    exec_prev = prepared.filter(pl.col("date") == d_prev)[PNL_EXEC_COL][0]
    assert pytest.approx(exec_prev, rel=1e-5) == 0.05

    exec_curr = prepared.filter(pl.col("date") == d_curr)[PNL_EXEC_COL][0]
    assert exec_curr is None

    filled = fill_after_ready(
        prepared,
        ["vwap"],
        ready_through_by_field={"vwap": d_prev},
    )

    assert filled.filter(pl.col("date") == d_curr)["vwap"][0] == 100.0

    assert filled.filter(pl.col("date") == d_curr)[PNL_EXEC_COL][0] is None

    delayed = apply_data_delay(filled, ["close", "vwap", "returns"], delay=1)
    assert delayed.filter(pl.col("date") == d_curr)[PNL_EXEC_COL][0] is None

    grid_with_premature_vwap = pl.DataFrame({
        "date": [d_prev, d_curr],
        "security_id": ["A", "A"],
        "close": [105.0, 110.0],
        "vwap": [100.0, 108.0],
        "returns": [0.01, 0.02],
    })
    blocked = prepare_grid(
        grid_with_premature_vwap,
        membership,
        ["close", "vwap", "returns"],
        pasteurize_on=False,
        mask_col="in_top3000",
        ready_through={"vwap": d_prev},
    )
    assert blocked.filter(pl.col("date") == d_curr)[PNL_EXEC_COL][0] is None
    assert pytest.approx(blocked.filter(pl.col("date") == d_prev)[PNL_EXEC_COL][0], rel=1e-5) == 0.05

    allowed = prepare_grid(
        grid_with_premature_vwap,
        membership,
        ["close", "vwap", "returns"],
        pasteurize_on=False,
        mask_col="in_top3000",
        ready_through={"vwap": d_curr},
    )
    assert pytest.approx(allowed.filter(pl.col("date") == d_curr)[PNL_EXEC_COL][0], rel=1e-5) == 110.0 / 108.0 - 1.0


def test_fill_after_ready_sorting_and_edge_cases() -> None:
    d1 = dt.date(2026, 10, 1)
    d2 = dt.date(2026, 10, 2)
    d3 = dt.date(2026, 10, 3)

    df_unsorted = pl.DataFrame({
        "date": [d3, d1, d2],
        "security_id": ["A", "A", "A"],
        "val": [None, 10.0, 20.0],
    })
    out = fill_after_ready(df_unsorted, ["val"], {"val": d2})
    assert out.filter(pl.col("date") == d3)["val"][0] == 20.0
    assert out["date"].to_list() == [d3, d1, d2]

    df_macro = pl.DataFrame({
        "date": [d1, d2, d3],
        "gdp": [100.0, 101.0, None],
    })
    out_macro = fill_after_ready(df_macro, ["gdp"], {"gdp": d2})
    assert out_macro["gdp"].to_list() == [100.0, 101.0, 101.0]
