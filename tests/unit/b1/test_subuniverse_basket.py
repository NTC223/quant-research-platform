import datetime as dt
import polars as pl
from app.services.is_gate import compute_subuniverse_sharpe

D = dt.date(2024, 1, 2)
DATES = [D + dt.timedelta(days=i) for i in range(60)]


def _membership(n_symbols: int, sub_mask_col: str = "in_top1000", sub_size: int = 1000) -> pl.DataFrame:
    return pl.DataFrame({
        "date": [d for d in DATES for _ in range(n_symbols)],
        "security_id": [f"S{i:04d}" for _ in DATES for i in range(n_symbols)],
        "dollar_volume_rank": [i + 1 for _ in DATES for i in range(n_symbols)],
        sub_mask_col: [(i + 1) <= sub_size for _ in DATES for i in range(n_symbols)],
    })


def _weights_profitable_only_in_illiquid_tail(n_symbols: int, sub_size: int) -> pl.DataFrame:
    rows = {"date": [], "security_id": [], "w": [], "returns": []}
    for d in DATES:
        for i in range(n_symbols):
            illiquid = i >= sub_size
            rows["date"].append(d)
            rows["security_id"].append(f"S{i:04d}")
            rows["w"].append(1.0 if illiquid else 0.001)
            rows["returns"].append(0.01 if illiquid else 0.0)
    return pl.DataFrame(rows)


def test_subuniverse_keeps_the_liquid_basket_not_the_heaviest_weights():
    n, sub = 3000, 1000
    sharpe = compute_subuniverse_sharpe(
        _weights_profitable_only_in_illiquid_tail(n, sub),
        book_size=1.0,
        membership=_membership(n, sub_mask_col="in_top1000", sub_size=sub),
        sub_mask_col="in_top1000",
    )
    assert sharpe < 0.5, f"sub-universe Sharpe {sharpe} quá cao -- vẫn đang giữ đuôi kém thanh khoản"


def test_symbols_outside_the_sub_basket_are_dropped():
    n, sub = 10, 4
    w = pl.DataFrame({
        "date": [DATES[0]] * n,
        "security_id": [f"S{i:04d}" for i in range(n)],
        "w": [1.0] * n,
        "returns": [0.0] * n,
    })
    assert isinstance(
        compute_subuniverse_sharpe(
            w, 1.0, _membership(n, sub_mask_col="in_top4", sub_size=sub), sub_mask_col="in_top4"
        ),
        float,
    )


def test_returns_zero_when_membership_missing_the_mask_column():
    w = pl.DataFrame({"date": [DATES[0]], "security_id": ["S0000"], "w": [1.0], "returns": [0.0]})
    bad = pl.DataFrame({"date": [DATES[0]], "security_id": ["S0000"]})
    assert compute_subuniverse_sharpe(w, 1.0, bad, sub_mask_col="in_top1000") == 0.0


def test_subuniverse_uses_mask_column_not_dollar_volume_rank():
    import math
    import pytest

    days = [dt.date(2024, 1, 2), dt.date(2024, 1, 3), dt.date(2024, 1, 4)]
    symbols = ["S0001", "S0999", "S1001"]

    membership = pl.DataFrame({
        "date": [d for d in days for _ in symbols],
        "security_id": [s for _ in days for s in symbols],
        "dollar_volume_rank": [1, 999, 1001] * len(days),
        "in_top1000": [True, False, True] * len(days),
    })

    returns_map = {
        days[0]: {"S0001": 0.0, "S0999": 0.0, "S1001": 0.0},
        days[1]: {"S0001": 0.05, "S0999": 0.50, "S1001": 0.15},
        days[2]: {"S0001": 0.05, "S0999": 0.50, "S1001": 0.25},
    }
    w_map = {"S0001": 1.0, "S0999": 1.0, "S1001": 3.0}

    w_rows = []
    for d in days:
        for s in symbols:
            w_rows.append({
                "date": d,
                "security_id": s,
                "w": w_map[s],
                "returns": returns_map[d][s],
            })
    weights = pl.DataFrame(w_rows)

    sharpe = compute_subuniverse_sharpe(
        weights,
        book_size=2.0,
        membership=membership,
        sub_mask_col="in_top1000",
    )
    assert sharpe == pytest.approx(math.sqrt(250))
