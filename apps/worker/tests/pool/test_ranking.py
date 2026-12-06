import numpy as np
import pytest

from app.pool.ranking import (
    RANKED,
    NEW,
    UNDEFINED,
    STALE,
    AlphaMetric,
    RankRow,
    assign_positions,
    classify,
    compute_rank_scores,
)


def _gen_series(mean: float, std: float, n: int = 250, seed: int = 42) -> np.ndarray:
    rng = np.random.default_rng(seed)
    raw = rng.standard_normal(n)
    raw_centered = raw - np.mean(raw)
    raw_scaled = raw_centered / np.std(raw_centered, ddof=1)
    return mean + std * raw_scaled


def test_ranking_order_known_ir() -> None:
    n = 250
    r1 = _gen_series(mean=0.02, std=0.01, n=n, seed=1)
    r2 = _gen_series(mean=0.015, std=0.01, n=n, seed=2)
    r3 = _gen_series(mean=0.01, std=0.01, n=n, seed=3)
    r4 = _gen_series(mean=0.005, std=0.01, n=n, seed=4)

    returns = {1: r1, 2: r2, 3: r3, 4: r4}
    weights = {1: 1.0, 2: 1.0, 3: 1.0, 4: 1.0}

    scores = compute_rank_scores(returns, weights, lookback_m=n)

    assert scores[1][0] == pytest.approx(2.0, abs=1e-5)
    assert scores[2][0] == pytest.approx(1.5, abs=1e-5)
    assert scores[3][0] == pytest.approx(1.0, abs=1e-5)
    assert scores[4][0] == pytest.approx(0.5, abs=1e-5)

    metrics = [
        AlphaMetric(alpha_id=1, has_row=True, points=n),
        AlphaMetric(alpha_id=2, has_row=True, points=n),
        AlphaMetric(alpha_id=3, has_row=True, points=n),
        AlphaMetric(alpha_id=4, has_row=True, points=n),
    ]

    rows = assign_positions(metrics, scores, lookback_m=n)
    by_aid = {r.alpha_id: r for r in rows}

    assert by_aid[1].rank_position == 1
    assert by_aid[1].rank_status == RANKED
    assert by_aid[2].rank_position == 2
    assert by_aid[3].rank_position == 3
    assert by_aid[4].rank_position == 4


def test_ranking_tie_breaks_alpha_id_ascending() -> None:
    n = 250
    r2 = _gen_series(mean=0.015, std=0.01, n=n, seed=10)
    r4 = _gen_series(mean=0.015, std=0.01, n=n, seed=10)

    returns = {2: r2, 4: r4}
    weights = {2: 1.0, 4: 1.0}
    scores = compute_rank_scores(returns, weights, lookback_m=n)

    metrics = [
        AlphaMetric(alpha_id=4, has_row=True, points=n),
        AlphaMetric(alpha_id=2, has_row=True, points=n),
    ]

    rows = assign_positions(metrics, scores, lookback_m=n)
    by_aid = {r.alpha_id: r for r in rows}

    assert by_aid[2].rank_position == 1
    assert by_aid[4].rank_position == 2


test_ranking_tie_breaks_version_id_ascending = test_ranking_tie_breaks_alpha_id_ascending


def test_backfilled_days_recorded() -> None:
    n = 250
    r1 = _gen_series(mean=0.01, std=0.01, n=n, seed=1)
    returns = {1: r1}
    weights = {1: 0.5}

    dates = list(range(n))
    mega_returns = {d: 0.005 for d in range(200, n)}

    scores = compute_rank_scores(
        returns, weights, mega_returns=mega_returns, dates=dates, lookback_m=n,
        weight_history={1: {}},
    )
    assert scores[1][1]["backfilled_days"] == 200

    metrics = [AlphaMetric(alpha_id=1, has_row=True, points=n)]
    rows = assign_positions(metrics, scores, lookback_m=n)

    assert rows[0].snapshot["backfilled_days"] == 200


def test_undefined_on_constant() -> None:
    n = 250
    r_const = np.full(n, 0.01)
    returns = {1: r_const}
    weights = {1: 1.0}

    scores = compute_rank_scores(returns, weights, lookback_m=n)
    assert scores[1][0] is None

    metrics = [AlphaMetric(alpha_id=1, has_row=True, points=n)]
    rows = assign_positions(metrics, scores, lookback_m=n)

    assert rows[0].rank_status == UNDEFINED
    assert rows[0].rank_position is None
    assert rows[0].rank_score is None


def test_classify_stale_when_no_row_today() -> None:
    m = AlphaMetric(alpha_id=1, has_row=False, points=250)
    assert classify(m, lookback_m=250) == STALE


def test_classify_new_when_not_enough_points() -> None:
    m = AlphaMetric(alpha_id=1, has_row=True, points=249, ir=1.5)
    assert classify(m, lookback_m=250) == NEW


def test_stale_wins_over_new_when_row_missing() -> None:
    m = AlphaMetric(alpha_id=1, has_row=False, points=10)
    assert classify(m, lookback_m=250) == STALE


def test_empty_eligible_set_is_valid() -> None:
    rows = assign_positions([AlphaMetric(1, False, 250)], {}, lookback_m=250)
    assert [r.rank_status for r in rows] == [STALE]
    assert rows[0].rank_score is None
    assert rows[0].rank_position is None


def _independent_pair(n: int = 250) -> tuple[np.ndarray, np.ndarray]:
    r_i = _gen_series(mean=0.01, std=0.02, n=n, seed=1)
    rng = np.random.default_rng(2)
    raw = rng.standard_normal(n)
    centered = r_i - r_i.mean()
    raw = raw - raw.mean()
    raw = raw - centered * (raw @ centered) / (centered @ centered)
    r_rest = 0.005 + 0.01 * raw / np.std(raw, ddof=1)
    return r_i, r_rest


def test_actual_days_use_each_days_prior_weight() -> None:
    n = 250
    r_i, r_rest = _independent_pair(n)
    dates = list(range(n))
    w_prev = np.array([0.1] * 125 + [0.4] * 125)
    r_p = w_prev * r_i + (1 - np.abs(w_prev)) * r_rest

    scores = compute_rank_scores(
        {1: r_i},
        {1: 0.9},
        mega_returns={d: float(r_p[d]) for d in dates},
        dates=dates,
        lookback_m=n,
        weight_history={1: {-1: 0.1, 124: 0.4}},
    )
    assert scores[1][0] == pytest.approx(0.5, abs=1e-9)


def test_weight_read_strictly_before_the_day() -> None:
    n = 250
    r_i, r_rest = _independent_pair(n)
    dates = list(range(n))
    w_prev = np.array([0.1] * 100 + [0.4] * 150)
    r_p = w_prev * r_i + (1 - np.abs(w_prev)) * r_rest

    scores = compute_rank_scores(
        {1: r_i},
        {1: 0.4},
        mega_returns={d: float(r_p[d]) for d in dates},
        dates=dates,
        lookback_m=n,
        weight_history={1: {-1: 0.1, 99: 0.4}},
    )
    assert scores[1][0] == pytest.approx(0.5, abs=1e-9)


def test_days_before_entering_pool_have_zero_weight() -> None:
    n = 250
    r_i, r_rest = _independent_pair(n)
    dates = list(range(n))

    scores = compute_rank_scores(
        {1: r_i},
        {1: 0.3},
        mega_returns={d: float(r_rest[d]) for d in dates},
        dates=dates,
        lookback_m=n,
        weight_history={1: {}},
    )
    assert scores[1][0] == pytest.approx(0.5, abs=1e-9)


def test_backfilled_days_use_todays_weight() -> None:
    n = 250
    r_i, r_rest = _independent_pair(n)
    dates = list(range(n))
    r_p = r_rest.copy()
    actual = {d: float(r_p[d]) for d in range(200, n)}

    scores = compute_rank_scores(
        {1: r_i, 2: r_rest},
        {1: 0.3, 2: 0.7},
        mega_returns=actual,
        dates=dates,
        lookback_m=n,
        weight_history={1: {}, 2: {-1: 1.0}},
    )
    assert scores[1][0] == pytest.approx(0.5, abs=1e-9)
    assert scores[1][1]["backfilled_days"] == 200


def test_actual_days_without_history_raise() -> None:
    n = 250
    r_i, _ = _independent_pair(n)
    dates = list(range(n))
    with pytest.raises(ValueError, match="weight_history"):
        compute_rank_scores(
            {1: r_i}, {1: 0.3},
            mega_returns={0: 0.001}, dates=dates, lookback_m=n,
        )


def test_window_is_sessions_not_data_days() -> None:
    import datetime as dt
    import polars as pl

    n = 20
    sessions = [dt.date(2026, 1, 1) + dt.timedelta(days=k) for k in range(n)]
    gap = sessions[7]
    data_days = [d for d in sessions if d != gap]
    df = pl.DataFrame({
        "alpha_id": [1] * len(data_days),
        "date": data_days,
        "r": [0.01 + 0.001 * (k % 4) for k in range(len(data_days))],
    })
    scores = compute_rank_scores(df, {1: 0.5}, lookback_m=n, weight_history={1: {}}, session_days=sessions)
    ir, meta = scores[1]
    assert ir is not None
    assert meta["backfilled_days"] == n

    old = compute_rank_scores(df, {1: 0.5}, lookback_m=n, weight_history={1: {}})
    assert old[1][0] is None
