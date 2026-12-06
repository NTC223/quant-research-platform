import numpy as np

from operator_accuracy.datasets.profile import profile
from operator_accuracy.datasets.synthetic import SCENARIOS, build_scenario


def test_deterministic():
    a = build_scenario("nan_sparse")
    b = build_scenario("nan_sparse")
    assert a.frame.equals(b.frame)


def test_shapes_and_columns():
    for s in SCENARIOS:
        p = build_scenario(s)
        assert {"date", "security_id", "x", "y", "x_t", "g", "in_universe"} <= set(p.frame.columns), s


def test_nan_sparse_fraction():
    x = build_scenario("nan_sparse").col("x")
    assert 0.04 < np.isnan(x).mean() < 0.06


def test_constant_has_zero_std_window():
    p = build_scenario("constant")
    x = p.col("x")[p.by_symbol()[0]]
    assert np.std(x[100:160]) == 0.0


def test_short_is_shorter_than_60():
    assert build_scenario("short").frame["date"].n_unique() == 40


def test_groups_sizes():
    prof = profile(build_scenario("groups"), "groups")
    assert sorted(prof["group_sizes"].values()) == [1, 2, 7, 15, 25]


def test_ties_has_ties():
    p = build_scenario("ties")
    row = p.col("x")[p.by_date()[0]]
    assert len(np.unique(row)) < len(row)
