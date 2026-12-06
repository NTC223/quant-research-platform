import datetime as dt
import polars as pl
from app.services.is_gate import evaluate_is_gate
from app.services.metrics import Metrics
from app.services.universe_registry import get_universe

DAYS = [dt.date(2024, 1, 1) + dt.timedelta(days=i) for i in range(1000)]


def _metrics():
    return Metrics(sharpe=2.0, returns=0.2, volatility=0.1, max_drawdown=-0.05,
                   turnover=0.2, win_rate=0.55, fitness=2.0, margin=0.01,
                   long_count=2, short_count=2)


def _check(checks):
    return next(c for c in checks if c["name"] == "Max weight")


def test_alpha_that_trades_one_single_day_fails():
    w = pl.DataFrame({
        "date": [DAYS[0]] * 200,
        "security_id": [f"S{i}" for i in range(200)],
        "w": [1.0 / 200] * 200,
    })
    checks, _ = evaluate_is_gate(_metrics(), w, 99.0, get_universe("TOP3000"), DAYS)
    c = _check(checks)
    assert c["status"] == "FAIL"
    assert c["value"]["ok_days_ratio"] < 0.01


def test_enough_instruments_on_enough_days_passes():
    dates, syms, ws = [], [], []
    for d in DAYS:
        for i in range(200):
            dates.append(d); syms.append(f"S{i}"); ws.append(1.0 / 200)
    checks, _ = evaluate_is_gate(_metrics(), pl.DataFrame({"date": dates, "security_id": syms, "w": ws}),
                                 99.0, get_universe("TOP3000"), DAYS)
    assert _check(checks)["status"] == "PASS"


def test_too_few_instruments_every_day_fails_even_with_low_max_weight():
    dates, syms, ws = [], [], []
    for d in DAYS:
        for i in range(50):
            dates.append(d); syms.append(f"S{i}"); ws.append(1.0 / 50)
    checks, _ = evaluate_is_gate(_metrics(), pl.DataFrame({"date": dates, "security_id": syms, "w": ws}),
                                 99.0, get_universe("TOP3000"), DAYS)
    c = _check(checks)
    assert c["status"] == "FAIL"
    assert c["value"]["max_weight"] < 0.10


def test_zero_weight_symbols_do_not_count_as_weighted():
    dates, syms, ws = [], [], []
    for d in DAYS:
        for i in range(200):
            dates.append(d); syms.append(f"S{i}"); ws.append(1.0 / 100 if i < 100 else 0.0)
    checks, _ = evaluate_is_gate(_metrics(), pl.DataFrame({"date": dates, "security_id": syms, "w": ws}),
                                 99.0, get_universe("TOP3000"), DAYS)
    assert _check(checks)["value"]["ok_days_ratio"] == 1.0
