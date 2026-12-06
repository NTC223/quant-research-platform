import datetime as dt
import polars as pl
import pytest
from app.services.is_gate import evaluate_is_gate
from app.services.metrics import Metrics
from app.services.universe_registry import get_universe

DAYS = [dt.date(2024, 1, 1) + dt.timedelta(days=i) for i in range(10)]


def _metrics(sharpe=0.0, fitness=0.0, turnover=0.0):
    return Metrics(
        sharpe=sharpe,
        returns=0.0,
        volatility=0.0,
        max_drawdown=0.0,
        turnover=turnover,
        win_rate=0.0,
        fitness=fitness,
        margin=0.0,
        long_count=0,
        short_count=0,
    )


def _check(checks, name):
    return next(c for c in checks if c["name"] == name)


@pytest.mark.parametrize(
    "weights",
    [
        pl.DataFrame(),
        pl.DataFrame({"date": [], "security_id": [], "w": []}),
        pl.DataFrame({
            "date": [DAYS[0]] * 5,
            "security_id": ["A", "B", "C", "D", "E"],
            "w": [0.0, 0.0, 0.0, 0.0, 0.0],
        }),
        pl.DataFrame({
            "date": [DAYS[0]] * 5,
            "security_id": ["A", "B", "C", "D", "E"],
            "w": [None, None, None, None, None],
        }),
    ],
    ids=["empty_df", "empty_schema", "all_zero_weights", "all_null_weights"],
)
def test_no_positions_reports_fitness_and_subuniverse_error(weights):
    spec = get_universe("TOP3000")
    checks, is_gate_pass = evaluate_is_gate(
        _metrics(sharpe=0.0, fitness=0.0, turnover=0.0),
        weights,
        subuniverse_sharpe=0.0,
        universe=spec,
        trading_days=DAYS,
    )

    assert len(checks) == 7
    expected_names = [
        "Sharpe",
        "Fitness",
        "Turnover (lower bound)",
        "Turnover (upper bound)",
        "Max weight",
        "Sub-universe Sharpe",
        "Self-correlation",
    ]
    assert [c["name"] for c in checks] == expected_names

    fitness = _check(checks, "Fitness")
    assert fitness == {
        "name": "Fitness",
        "status": "ERROR",
        "value": None,
        "cutoff": None,
        "message": "Fitness check error.",
    }

    sub = _check(checks, "Sub-universe Sharpe")
    assert sub == {
        "name": "Sub-universe Sharpe",
        "status": "ERROR",
        "value": None,
        "cutoff": None,
        "message": "Sub-universe universe Sharpe check error.",
    }

    assert _check(checks, "Sharpe")["status"] == "FAIL"
    assert _check(checks, "Turnover (lower bound)")["status"] == "FAIL"
    assert _check(checks, "Turnover (upper bound)")["status"] == "PASS"
    assert _check(checks, "Max weight")["status"] == "FAIL"
    assert _check(checks, "Self-correlation")["status"] == "PENDING"

    assert is_gate_pass is False


def test_normal_weights_gives_no_error_statuses():
    spec = get_universe("TOP3000")
    weights = pl.DataFrame({
        "date": [DAYS[0]] * 5,
        "security_id": ["A", "B", "C", "D", "E"],
        "w": [0.2, 0.2, 0.2, 0.2, 0.2],
    })

    checks, is_pass = evaluate_is_gate(
        _metrics(sharpe=2.0, fitness=2.0, turnover=0.2),
        weights,
        subuniverse_sharpe=2.0,
        universe=spec,
        trading_days=DAYS,
    )
    assert not any(c["status"] == "ERROR" for c in checks)
    assert _check(checks, "Fitness")["status"] == "PASS"

    checks, is_pass = evaluate_is_gate(
        _metrics(sharpe=2.0, fitness=0.5, turnover=0.2),
        weights,
        subuniverse_sharpe=2.0,
        universe=spec,
        trading_days=DAYS,
    )
    assert not any(c["status"] == "ERROR" for c in checks)
    assert _check(checks, "Fitness")["status"] == "FAIL"


def test_partial_positions_gives_no_error_statuses():
    spec = get_universe("TOP3000")
    weights = pl.DataFrame({
        "date": [DAYS[0], DAYS[1]],
        "security_id": ["A", "A"],
        "w": [0.2, 0.0],
    })
    checks, _ = evaluate_is_gate(
        _metrics(sharpe=1.5, fitness=1.5, turnover=0.2),
        weights,
        subuniverse_sharpe=1.5,
        universe=spec,
        trading_days=DAYS,
    )
    assert not any(c["status"] == "ERROR" for c in checks)
    assert _check(checks, "Fitness")["status"] == "PASS"
    assert _check(checks, "Sub-universe Sharpe")["status"] == "PASS"


def test_universe_without_sub_basket_and_no_positions_reports_fitness_error_and_subuniverse_pending():
    spec = get_universe("STUB5")
    empty_weights = pl.DataFrame()
    checks, is_gate_pass = evaluate_is_gate(
        _metrics(sharpe=0.0, fitness=0.0, turnover=0.0),
        empty_weights,
        subuniverse_sharpe=0.0,
        universe=spec,
        trading_days=DAYS,
    )

    fitness = _check(checks, "Fitness")
    assert fitness["status"] == "ERROR"
    assert fitness["message"] == "Fitness check error."

    sub = _check(checks, "Sub-universe Sharpe")
    assert sub["status"] == "PENDING"
    assert sub["value"] is None
    assert sub["cutoff"] is None
    assert sub["message"] == "Universe STUB5 has no next liquid basket; sub-universe test not applicable."

    assert is_gate_pass is False
