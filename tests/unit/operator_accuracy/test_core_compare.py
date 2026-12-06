import numpy as np
from operator_accuracy.core import Convention, Level, Label, SourceOutput
from operator_accuracy.compare import compare, compare_partition, classify
from operator_accuracy.tolerances import load_tolerances, Tolerance

NaN = np.nan
TOL = Tolerance(ne=1e-9)


def _out(v, conv=()):
    return SourceOutput(value=np.asarray(v, float), raw=None, conventions=conv, level=Level.NATIVE, core="x")


def test_compare_exact_match():
    r = compare(np.array([1.0, 2.0, NaN]), np.array([1.0, 2.0, NaN]), TOL)
    assert r.n_rows == 3 and r.n_compared == 2 and r.mask_agreement == 1.0
    assert r.max_abs_err == 0.0 and r.norm_max_err == 0.0 and r.within_tolerance


def test_compare_errors_computed_on_overlap_only():
    r = compare(np.array([1.0, 2.0, 4.0]), np.array([1.0, 2.5, 3.0]), TOL)
    assert r.max_abs_err == 1.0
    assert abs(r.max_rel_err - 1.0 / 3.0) < 1e-15
    assert abs(r.rmse - np.sqrt((0 + 0.25 + 1.0) / 3)) < 1e-15
    assert abs(r.norm_max_err - 1.0 / 3.0) < 1e-15
    assert not r.within_tolerance


def test_compare_mask_mismatch_listed():
    r = compare(np.array([1.0, NaN, 3.0]), np.array([1.0, 2.0, NaN]), TOL)
    assert r.mask_agreement == 1 / 3 and r.mask_mismatches == [1, 2] and not r.within_tolerance


def test_compare_inf_is_nan():
    r = compare(np.array([np.inf, 1.0]), np.array([NaN, 1.0]), TOL)
    assert r.mask_agreement == 1.0 and r.within_tolerance


def test_compare_no_overlap():
    r = compare(np.array([NaN, NaN]), np.array([NaN, NaN]), TOL)
    assert r.n_compared == 0 and np.isnan(r.max_abs_err) and np.isnan(r.norm_max_err) and r.within_tolerance


def test_compare_ne_boundary():
    b = 1000.0
    assert compare(np.array([b + 0.9e-6]), np.array([b]), TOL).within_tolerance
    assert not compare(np.array([b + 2.0e-6]), np.array([b]), TOL).within_tolerance


def test_partition_relabel_ok_and_violation():
    groups = [np.array([0, 1, 2, 3])]
    ok = compare_partition(np.array([0., 1., 1., 2.]), np.array([2., 0., 0., 1.]), groups)
    assert ok.within_tolerance and ok.max_abs_err == 0 and ok.norm_max_err == 0.0
    bad = compare_partition(np.array([0., 1., 1., 2.]), np.array([2., 0., 1., 1.]), groups)
    assert not bad.within_tolerance and bad.max_abs_err >= 1


def test_classify_labels():
    good = compare(np.array([1.0]), np.array([1.0]), TOL)
    bad = compare(np.array([1.0]), np.array([2.0]), TOL)
    shim = (Convention("ddof", "output_shim", "s*k", "r"),)
    assert classify(good, _out([1.0]), known=False) is Label.MATCH
    assert classify(good, _out([1.0], shim), known=False) is Label.MATCH_WITH_SHIM
    assert classify(bad, _out([2.0]), known=False) is Label.MISMATCH
    assert classify(bad, _out([2.0]), known=True) is Label.KNOWN_DIVERGENCE


def test_load_tolerances_defaults():
    t = load_tolerances()
    assert t["default"] == Tolerance(ne=1e-9)
    assert t["exact"] == Tolerance(ne=0.0, exact=True)
    assert t["rolling_moment"] == Tolerance(ne=1e-7)
    assert "residual" not in t


def test_compare_ne_b_near_zero_not_red():
    b = np.array([100.0, 1e-15])
    a = np.array([100.0, 1e-15 + 1e-8])
    r = compare(a, b, TOL)
    assert r.scale == 100.0
    assert abs(r.norm_max_err - 1e-10) < 1e-15
    assert r.within_tolerance


def test_compare_ne_scale_zero():
    r_zeros = compare(np.array([0.0, 0.0]), np.array([0.0, 0.0]), TOL)
    assert r_zeros.scale == 0.0 and r_zeros.norm_max_err == 0.0 and r_zeros.within_tolerance

    r_a_nonzero = compare(np.array([1e-5]), np.array([0.0]), TOL)
    assert r_a_nonzero.scale == 1e-5 and r_a_nonzero.norm_max_err == 1.0 and not r_a_nonzero.within_tolerance


def test_compare_exact_tolerance():
    exact_tol = Tolerance(ne=0.0, exact=True)
    assert compare(np.array([1.0, 2.0]), np.array([1.0, 2.0]), exact_tol).within_tolerance
    assert not compare(np.array([1.0, 2.0]), np.array([1.0, 2.0 + 1e-12]), exact_tol).within_tolerance
    assert compare(np.array([0.0, 0.0]), np.array([0.0, 0.0]), exact_tol).within_tolerance
