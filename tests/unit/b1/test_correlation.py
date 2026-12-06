import datetime as dt
import polars as pl
import pytest
from app.services.correlation import decide_correlation, pairwise_corr, self_corr_window

D0 = dt.date(2020, 1, 1)
WINDOW = (D0, D0 + dt.timedelta(days=4 * 365))
TH = {"corr_threshold": 0.70, "corr_sharpe_margin": 1.1, "min_overlap_days": 252}


def _series(n=400, sign=1.0, offset=0):
    return pl.DataFrame({
        "date": [D0 + dt.timedelta(days=i + offset) for i in range(n)],
        "pnl": [sign * ((i % 7) - 3) for i in range(n)],
    })


def test_identical_series_correlate_at_one():
    r = pairwise_corr(_series(), _series(), WINDOW, 252)
    assert not r.skipped
    assert abs(r.rho - 1.0) < 1e-9


def test_too_few_common_days_is_skipped_not_zero():
    r = pairwise_corr(_series(n=100), _series(n=100), WINDOW, 252)
    assert r.skipped
    assert r.rho is None
    assert r.overlap_days == 100


def test_window_clips_before_correlating():
    narrow = (D0, D0 + dt.timedelta(days=10))
    r = pairwise_corr(_series(), _series(), narrow, min_overlap_days=1)
    assert r.overlap_days == 11


def test_empty_pool_passes():
    d = decide_correlation(_series(), 1.0, [], WINDOW, TH)
    assert d.passed and d.max_corr is None and d.correlated == []


def test_sharpe_escape_uses_max_over_the_CORRELATED_set_not_the_whole_pool():
    pool = [
        (1, _series(sign=-1.0), 10.0),
        (2, _series(sign=1.0), 1.0),
    ]
    d = decide_correlation(_series(), candidate_sharpe=2.0, pool=pool, window=WINDOW, thresholds=TH)
    assert d.passed, "bị loại oan -- max đang lấy trên toàn pool thay vì tập tương quan"
    assert d.correlated == [2]


def test_rejected_when_it_does_not_beat_a_correlated_alpha_by_the_margin():
    pool = [(2, _series(sign=1.0), 2.0)]
    d = decide_correlation(_series(), candidate_sharpe=2.1, pool=pool, window=WINDOW, thresholds=TH)
    assert not d.passed
    assert d.against == 2


def test_admitted_when_it_beats_every_correlated_alpha_by_the_margin():
    pool = [(2, _series(sign=1.0), 2.0)]
    d = decide_correlation(_series(), candidate_sharpe=2.2, pool=pool, window=WINDOW, thresholds=TH)
    assert d.passed


def test_skipped_pairs_are_reported_and_excluded_from_C():
    pool = [(3, _series(n=50), 5.0)]
    d = decide_correlation(_series(), 1.0, pool, WINDOW, TH)
    assert d.passed and d.skipped == [(3, 50)] and d.correlated == []


def test_module_does_not_import_infrastructure():
    import app.services.correlation as m
    src = open(m.__file__).read()
    for banned in ("aiokafka", "asyncpg", "app.db", "app.consumer"):
        assert banned not in src, f"correlation phải thuần, đang import {banned}"


def test_pairwise_corr_constant_series_skipped():
    flat = pl.DataFrame({"date": [D0 + dt.timedelta(days=i) for i in range(400)], "pnl": [1.0] * 400})
    r = pairwise_corr(flat, _series(), WINDOW, 252)
    assert r.skipped
    assert r.rho is None


@pytest.mark.parametrize("anchor", [dt.date(2026, 1, 5), dt.date(2026, 11, 4), dt.date(2026, 12, 30)])
def test_self_corr_window_covers_four_years_of_is(anchor):
    from app.services.is_window import is_window_bounds
    is_start, is_end = is_window_bounds(anchor)
    days = pl.date_range(is_start, is_end, "1d", eager=True)
    sessions = [d for d in days.to_list() if d.weekday() < 5]
    pnl = pl.DataFrame({"date": sessions, "pnl": [float(i % 5) for i in range(len(sessions))]})
    window = self_corr_window(anchor, 4)
    assert window[1] == is_end
    r = pairwise_corr(pnl, pnl, window, 252)
    assert r.overlap_days >= 4 * 250 - 10
