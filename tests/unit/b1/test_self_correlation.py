import datetime as dt
import polars as pl
from app.services.correlation import (
    evaluate_self_correlation, decide_correlation, DEFAULT_MIN_OVERLAP_DAYS,
)

D0 = dt.date(2020, 1, 1)
WINDOW = (D0, D0 + dt.timedelta(days=4 * 365))
TH = {"corr_threshold": 0.70, "corr_sharpe_margin": 1.1, "min_overlap_days": 252}


def _series(n=400, sign=1.0, offset=0):
    return pl.DataFrame({
        "date": [D0 + dt.timedelta(days=i + offset) for i in range(n)],
        "pnl": [sign * ((i % 7) - 3) for i in range(n)],
    })


def test_default_min_overlap_days_is_252():
    assert DEFAULT_MIN_OVERLAP_DAYS == 252


def test_empty_pool_passes_with_max_corr_none():
    r = evaluate_self_correlation(_series(), 1.0, [], WINDOW, TH)
    assert r.passed and r.max_corr is None and r.min_corr is None and r.correlated == []


def test_max_and_min_reflect_every_pair_not_just_correlated_ones():
    pool = [
        (1, _series(sign=-1.0), 10.0),
        (2, _series(sign=1.0), 1.0),
    ]
    r = evaluate_self_correlation(_series(), candidate_sharpe=2.0, pool=pool, window=WINDOW, thresholds=TH)
    assert r.max_corr == 1.0
    assert abs(r.min_corr - (-1.0)) < 1e-9
    assert r.all_rhos == [(1, -1.0), (2, 1.0)] or set(r.all_rhos) == {(1, -1.0), (2, 1.0)}
    assert r.correlated == [(2, 1.0)]


def test_agrees_with_decide_correlation_on_passed_and_max_corr():
    pool = [(2, _series(sign=1.0), 2.0)]
    for candidate_sharpe in (2.1, 2.2):
        old = decide_correlation(_series(), candidate_sharpe, pool, WINDOW, TH)
        new = evaluate_self_correlation(_series(), candidate_sharpe, pool, WINDOW, TH)
        assert old.passed == new.passed
        assert old.max_corr == new.max_corr


def test_skipped_pairs_excluded_from_all_rhos_and_correlated():
    pool = [(3, _series(n=50), 5.0)]
    r = evaluate_self_correlation(_series(), 1.0, pool, WINDOW, TH)
    assert r.passed and r.skipped == [(3, 50)] and r.correlated == [] and r.all_rhos == []


def test_module_still_does_not_import_infrastructure():
    import app.services.correlation as m
    src = open(m.__file__).read()
    for banned in ("aiokafka", "asyncpg", "app.db", "app.consumer"):
        assert banned not in src, f"correlation.py phải thuần, đang import {banned}"
