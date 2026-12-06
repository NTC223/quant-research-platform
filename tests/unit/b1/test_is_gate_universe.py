import datetime as dt
import polars as pl
from app.services.is_gate import evaluate_is_gate, subuniverse_cutoff
from app.services.metrics import Metrics
from app.services.universe_registry import get_universe

DAYS = [dt.date(2024, 1, 1) + dt.timedelta(days=i) for i in range(10)]


def _metrics(sharpe=2.0):
    return Metrics(sharpe=sharpe, returns=0.2, volatility=0.1, max_drawdown=-0.05,
                   turnover=0.2, win_rate=0.55, fitness=2.0, margin=0.01,
                   long_count=2, short_count=2)


def _weights():
    return pl.DataFrame({
        "date": [DAYS[0]] * 5,
        "security_id": ["A", "B", "C", "D", "E"],
        "w": [0.2, 0.2, 0.2, 0.2, 0.2],
    })


def _check(checks, name):
    return next(c for c in checks if c["name"] == name)


def test_subuniverse_cutoff_uses_registry_sizes_not_hardcoded_constants():
    assert abs(subuniverse_cutoff(1000, 3000, 1.0) - 0.4330127) < 1e-6


def test_subuniverse_passes_when_exactly_equal_to_cutoff():
    spec = get_universe("TOP3000")
    cutoff = subuniverse_cutoff(1000, 3000, 2.0)
    checks, _ = evaluate_is_gate(_metrics(2.0), _weights(), cutoff, spec, DAYS)
    assert _check(checks, "Sub-universe Sharpe")["status"] == "PASS"


def test_subuniverse_fails_just_below_cutoff():
    spec = get_universe("TOP3000")
    cutoff = subuniverse_cutoff(1000, 3000, 2.0)
    checks, _ = evaluate_is_gate(_metrics(2.0), _weights(), cutoff - 1e-9, spec, DAYS)
    assert _check(checks, "Sub-universe Sharpe")["status"] == "FAIL"


def test_universe_without_sub_basket_reports_pending_not_fail():
    spec = get_universe("STUB5")
    checks, _ = evaluate_is_gate(_metrics(2.0), _weights(), 0.0, spec, DAYS)
    assert _check(checks, "Sub-universe Sharpe")["status"] == "PENDING"
