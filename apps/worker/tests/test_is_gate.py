import datetime as dt
import polars as pl
import pytest

from apps.worker.app.services.correlation import SelfCorrResult
from apps.worker.app.services.metrics import Metrics
from apps.worker.app.services.is_gate import (
    build_self_correlation_check,
    compute_subuniverse_sharpe,
    evaluate_is_gate,
    subuniverse_cutoff,
)


def _m(**overrides) -> Metrics:
    defaults = {
        "sharpe": 2.0,
        "fitness": 1.5,
        "turnover": 0.05,
        "returns": 0.2,
        "volatility": 0.1,
        "max_drawdown": -0.1,
        "margin": 0.01,
        "win_rate": 0.55,
        "long_count": 10,
        "short_count": 10,
    }
    defaults.update(overrides)
    return Metrics(**defaults)


def _w() -> pl.DataFrame:
    dates = [dt.date(2024, 1, 1), dt.date(2024, 1, 2)]
    symbols = [f"SYM_{i:02d}" for i in range(20)]
    rows = []
    for d in dates:
        for s in symbols:
            rows.append({
                "date": d,
                "security_id": s,
                "w": 1.0 / 20.0,
                "w_eff": 1.0 / 20.0,
                "returns": 0.01,
            })
    return pl.DataFrame(rows)


def test_turnover_is_two_separate_checks() -> None:
    checks, _ = evaluate_is_gate(_m(turnover=0.0476), _w(), 0.76)
    names = [c["name"] for c in checks if "urnover" in c["name"]]
    assert len(names) == 2


def test_no_short_circuit_every_check_evaluated() -> None:
    checks, ok = evaluate_is_gate(_m(sharpe=1.0, fitness=0.61), _w(), 0.76)
    assert ok is False
    assert any(c["name"] == "Sub-universe Sharpe" for c in checks)


def test_gate_pass_is_projection_of_no_fail() -> None:
    checks, ok = evaluate_is_gate(_m(sharpe=2.0, fitness=1.5), _w(), 5.0)
    assert ok == all(c["status"] != "FAIL" for c in checks)


def test_self_correlation_is_pending_not_fail() -> None:
    checks, _ = evaluate_is_gate(_m(), _w(), 1.0)
    corr = [c for c in checks if "orrelation" in c["name"]][0]
    assert corr["status"] == "PENDING"


def test_subuniverse_cutoff_formula() -> None:
    assert subuniverse_cutoff(1000, 3000, 2.73) == pytest.approx(1.18, abs=0.01)


def test_self_correlation_check_pending_when_no_result():
    c = build_self_correlation_check(None, threshold=0.70, margin=1.1)
    assert c["name"] == "Self-correlation"
    assert c["status"] == "PENDING"
    assert c["value"] is None
    assert c["cutoff"] == 0.70


def test_self_correlation_check_error_is_fail_not_pending():
    c = build_self_correlation_check(None, threshold=0.70, margin=1.1, error="db timeout")
    assert c["status"] == "FAIL"
    assert "db timeout" in c["message"]
    assert "failed to compute" in c["message"].lower()


def test_self_correlation_check_pass_no_correlated_alphas():
    r = SelfCorrResult(passed=True, max_corr=None, min_corr=None)
    c = build_self_correlation_check(r, threshold=0.70, margin=1.1)
    assert c["status"] == "PASS"
    assert c["message"] == "No correlated alphas found."


def test_self_correlation_check_pass_below_threshold():
    r = SelfCorrResult(passed=True, max_corr=0.5, min_corr=0.1, correlated=[])
    c = build_self_correlation_check(r, threshold=0.70, margin=1.1)
    assert c["status"] == "PASS"
    assert c["value"] == 0.5
    assert "below cutoff" in c["message"]


def test_self_correlation_check_pass_via_sharpe_margin():
    r = SelfCorrResult(passed=True, max_corr=0.85, min_corr=0.2, correlated=[(2, 0.85)])
    c = build_self_correlation_check(r, threshold=0.70, margin=1.1)
    assert c["status"] == "PASS"
    assert "sharpe" in c["message"].lower()
    assert "exceeds cutoff" in c["message"]


def test_self_correlation_check_fail_above_threshold():
    r = SelfCorrResult(passed=False, max_corr=0.9, min_corr=0.3, correlated=[(2, 0.9)], against_alpha_id=2)
    c = build_self_correlation_check(r, threshold=0.70, margin=1.1)
    assert c["status"] == "FAIL"
    assert c["value"] == 0.9
    assert "above cutoff" in c["message"]


def test_compute_subuniverse_sharpe_missing_mask_column_returns_zero():
    from apps.worker.app.services.is_gate import compute_subuniverse_sharpe
    d = dt.date(2024, 1, 1)
    weights = pl.DataFrame({"date": [d], "security_id": ["A"], "w": [1.0], "returns": [0.01]})
    membership = pl.DataFrame({"date": [d], "security_id": ["A"]})
    assert compute_subuniverse_sharpe(weights, 100.0, membership, sub_mask_col="in_top1000") == 0.0


def test_compute_subuniverse_sharpe_filters_by_sub_mask_col():
    from apps.worker.app.services.is_gate import compute_subuniverse_sharpe
    import math
    days = [dt.date(2024, 1, 1), dt.date(2024, 1, 2), dt.date(2024, 1, 3)]
    membership = pl.DataFrame({
        "date": [d for d in days for _ in range(3)],
        "security_id": ["A", "B", "C"] * len(days),
        "in_sub": [True, False, True] * len(days),
    })
    weights = pl.DataFrame({
        "date": [d for d in days for _ in range(3)],
        "security_id": ["A", "B", "C"] * len(days),
        "w": [1.0, 1.0, 3.0] * len(days),
        "returns": [
            0.0, 0.0, 0.0,
            0.05, 0.50, 0.15,
            0.05, 0.50, 0.25,
        ],
    })
    sharpe = compute_subuniverse_sharpe(weights, 2.0, membership, sub_mask_col="in_sub")
    assert sharpe == pytest.approx(math.sqrt(250))


def _weight_ratio(checks) -> float:
    return next(c for c in checks if c["name"] == "Max weight")["value"]["ok_days_ratio"]


def test_weight_check_ignores_leading_empty_days():
    days = [dt.date(2019, 1, 1) + dt.timedelta(days=i) for i in range(1236)]
    first = days[248]
    held = [d for d in days if d >= first]
    weights = pl.DataFrame({
        "date": [d for d in held for _ in range(200)],
        "security_id": [f"S{j:03d}" for _ in held for j in range(200)],
        "w": [1.0 / 200] * (len(held) * 200),
    })
    checks, _ = evaluate_is_gate(_m(), weights, 1.0, trading_days=days)
    assert _weight_ratio(checks) == pytest.approx(1.0)


def test_weight_check_no_weights_ratio_zero():
    days = [dt.date(2024, 1, 1), dt.date(2024, 1, 2)]
    weights = pl.DataFrame({"date": days, "security_id": ["A", "B"], "w": [0.0, 0.0]})
    checks, _ = evaluate_is_gate(_m(), weights, 1.0, trading_days=days)
    assert _weight_ratio(checks) == 0.0


def test_sub_pnl_equals_main_pnl_when_sub_is_whole_universe():
    from app.services.portfolio import compute_pnl
    from app.services.metrics import compute_metrics, daily_traded
    d_warmup = dt.date(2024, 12, 31)
    days = [dt.date(2025, 1, 1), dt.date(2025, 1, 2), dt.date(2025, 1, 3)]
    all_days = [d_warmup] + days
    rows = [
        {"date": d_warmup, "security_id": "A", "w": 1000.0, "returns": 0.0, "pnl_exec": 0.0},
        {"date": d_warmup, "security_id": "B", "w": -1000.0, "returns": 0.0, "pnl_exec": 0.0},
        {"date": days[0], "security_id": "A", "w": 1000.0, "returns": 0.01, "pnl_exec": 0.005},
        {"date": days[0], "security_id": "B", "w": -1000.0, "returns": -0.01, "pnl_exec": -0.005},
        {"date": days[1], "security_id": "A", "w": 1000.0, "returns": 0.02, "pnl_exec": 0.001},
        {"date": days[1], "security_id": "B", "w": -1000.0, "returns": -0.02, "pnl_exec": -0.001},
        {"date": days[2], "security_id": "A", "w": 1000.0, "returns": -0.01, "pnl_exec": -0.002},
        {"date": days[2], "security_id": "B", "w": -1000.0, "returns": 0.01, "pnl_exec": 0.002},
    ]
    weights_full = pl.DataFrame(rows).sort(["security_id", "date"]).with_columns(
        pl.col("w").shift(1).over("security_id").alias("w_eff")
    )
    membership = pl.DataFrame({
        "date": [d for d in all_days for _ in ("A", "B")],
        "security_id": ["A", "B"] * len(all_days),
        "in_sub": [True] * (len(all_days) * 2),
    })
    book = 2000.0
    main_pnl = compute_pnl(weights_full, returns_col="returns", exec_col="pnl_exec").filter(pl.col("date") >= days[0])
    main_weights = weights_full.filter(pl.col("date") >= days[0])
    main_traded = daily_traded(weights_full, start=days[0])
    main_metrics = compute_metrics(
        main_pnl["pnl"].to_list(), main_weights, book_size=book, traded=main_traded["traded"].to_list(),
    )
    sub_sharpe = compute_subuniverse_sharpe(
        weights_full, book, membership, "in_sub", is_start=days[0], exec_col="pnl_exec",
    )
    assert sub_sharpe == pytest.approx(main_metrics.sharpe)


def test_sub_uses_march_31_position_on_april_1():
    days = [dt.date(2020, 3, 30), dt.date(2020, 3, 31), dt.date(2020, 4, 1), dt.date(2020, 4, 2)]
    rows = [
        {"date": days[0], "security_id": "A", "w": 1000.0, "returns": 0.0},
        {"date": days[0], "security_id": "B", "w": -1000.0, "returns": 0.0},
        {"date": days[1], "security_id": "A", "w": 1000.0, "returns": 0.0},
        {"date": days[1], "security_id": "B", "w": -1000.0, "returns": 0.0},
        {"date": days[2], "security_id": "A", "w": 1000.0, "returns": 0.05},
        {"date": days[2], "security_id": "B", "w": -1000.0, "returns": -0.05},
        {"date": days[3], "security_id": "A", "w": 1000.0, "returns": 0.02},
        {"date": days[3], "security_id": "B", "w": -1000.0, "returns": -0.02},
    ]
    weights_full = pl.DataFrame(rows)
    membership = pl.DataFrame({
        "date": [d for d in days for _ in ("A", "B")],
        "security_id": ["A", "B"] * len(days),
        "in_sub": [True] * (len(days) * 2),
    })
    sharpe = compute_subuniverse_sharpe(weights_full, 2000.0, membership, "in_sub", is_start=days[0])
    assert sharpe > 0.0


def test_sub_first_is_day_has_pnl_with_warmup():
    d_warmup = dt.date(2025, 1, 2)
    d_is1 = dt.date(2025, 1, 3)
    d_is2 = dt.date(2025, 1, 6)
    days = [d_warmup, d_is1, d_is2]
    rows = [
        {"date": d_warmup, "security_id": "A", "w": 1000.0, "returns": 0.0},
        {"date": d_warmup, "security_id": "B", "w": -1000.0, "returns": 0.0},
        {"date": d_is1, "security_id": "A", "w": 1000.0, "returns": 0.05},
        {"date": d_is1, "security_id": "B", "w": -1000.0, "returns": -0.05},
        {"date": d_is2, "security_id": "A", "w": 1000.0, "returns": 0.02},
        {"date": d_is2, "security_id": "B", "w": -1000.0, "returns": -0.02},
    ]
    weights_full = pl.DataFrame(rows)
    membership = pl.DataFrame({
        "date": [d for d in days for _ in ("A", "B")],
        "security_id": ["A", "B"] * len(days),
        "in_sub": [True] * (len(days) * 2),
    })
    sharpe = compute_subuniverse_sharpe(weights_full, 2000.0, membership, "in_sub", is_start=d_is1)
    assert sharpe > 0.0


def test_no_sub_universe_returns_zero():
    days = [dt.date(2025, 1, 1)]
    weights_full = pl.DataFrame([{"date": days[0], "security_id": "A", "w": 100.0, "returns": 0.01}])
    membership = pl.DataFrame([{"date": days[0], "security_id": "A", "other_col": True}])
    assert compute_subuniverse_sharpe(weights_full, 100.0, membership, "missing_mask") == 0.0

