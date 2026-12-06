import math
import numpy as np
import pytest

from app.pool.sharpe_stats import (
    Moments,
    daily_moments,
    expected_max_sharpe,
    psr,
)


def test_psr_sample_answers():
    assert psr(0.458, 0.0, 24, 0.0, 3.0) == pytest.approx(0.982, abs=1e-3)
    assert psr(0.458, 0.0, 24, -2.448, 10.164) == pytest.approx(0.913, abs=1e-3)
    assert psr(0.458, 0.0, 36, -2.448, 10.164) == pytest.approx(0.953, abs=1e-3)


def test_expected_max_sharpe_sample_answer():
    v = 1.0 / (2.0 * 250.0)
    assert expected_max_sharpe(v, 100.0) == pytest.approx(0.1132, abs=1e-3)


def test_dsr_paper_example_via_psr():
    sr_target = 2.5 / math.sqrt(250.0)
    v = 1.0 / (2.0 * 250.0)
    assert psr(sr_target, expected_max_sharpe(v, 100.0), 1250, -3.0, 10.0) == pytest.approx(0.9004, abs=1e-3)
    assert psr(sr_target, expected_max_sharpe(v, 46.0), 1250, -3.0, 10.0) == pytest.approx(0.9505, abs=1e-3)
    assert psr(sr_target, expected_max_sharpe(v, 88.0), 1250, 0.0, 3.0) == pytest.approx(0.9505, abs=1e-3)


def test_trials_edges():
    v = 1.0 / (2.0 * 250.0)
    assert expected_max_sharpe(v, 1.0) == 0.0
    assert expected_max_sharpe(v, 0.5) == 0.0

    assert expected_max_sharpe(v, 1.2) == 0.0

    assert expected_max_sharpe(0.0, 100.0) == 0.0


def test_kurtosis_is_pearson():
    rng = np.random.default_rng(12345)
    r = rng.normal(loc=0.001, scale=0.02, size=100_000)
    m = daily_moments(r)
    assert m is not None
    assert isinstance(m, Moments)
    assert m.n == 100_000
    assert m.kurt == pytest.approx(3.0, abs=0.05)
    assert m.skew == pytest.approx(0.0, abs=0.05)


def test_daily_moments_edge_cases():
    assert daily_moments(np.array([])) is None
    assert daily_moments(np.array([0.01])) is None
    assert daily_moments(np.array([0.01, 0.01, 0.01])) is None


def test_psr_pearson_boundary_returns_limit_not_zero():
    r = np.array([1.0, 0.0, 0.0]) + (np.sqrt(8.0 / 3.0) - 1.0 / 3.0)
    m = daily_moments(r)
    assert m is not None and m.sr > 0
    assert psr(m.sr, 0.0, m.n, m.skew, m.kurt) == 1.0


def test_psr_zero_denominator_equal_sr_gives_half():
    assert psr(0.5, 0.5, 100, 4.0, 5.0) == 0.5
    assert psr(0.4, 0.5, 100, 4.0, 5.0) == 0.0


def test_psr_gt_half_iff_positive_sr():
    rng = np.random.default_rng(7)
    for _ in range(200):
        r = rng.standard_t(3, size=rng.integers(2, 400)) * 0.01 + rng.normal(0, 0.002)
        m = daily_moments(r)
        if m is None:
            continue
        assert (psr(m.sr, 0.0, m.n, m.skew, m.kurt) > 0.5) == (m.sr > 0)

