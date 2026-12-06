import pytest

from alpha_dsl.errors import SemanticError
from wq_e2e import cs_frame, run_expr, ts_frame


def test_rank_rate_zero_is_normalized():
    f = cs_frame(x=[4.0, 3.0, 6.0, 10.0, 2.0])
    assert run_expr("rank(x, rate=0)", f) == [0.5, 0.25, 0.75, 1.0, 0.0]


def test_rank_rate_negative_rejected():
    with pytest.raises(SemanticError, match="rate"):
        run_expr("rank(x, rate=-1)", cs_frame(x=[1.0, 2.0]))


@pytest.mark.parametrize("ignore", ['"NaN 0"', '"NAN 0"', "'nan 0'"])
def test_kth_element_doc_example_via_dsl(ignore):
    f = ts_frame(x=[0.5, None, None, 0.7, 0.0])
    assert run_expr(f'kth_element(x, 5, k="1", ignore={ignore})', f) == [0.5, 0.5, 0.5, 0.7, 0.7]


def test_kth_element_bad_ignore_token():
    with pytest.raises(SemanticError, match="ignore"):
        run_expr('kth_element(x, 5, 1, ignore="NaN abc")', ts_frame(x=[1.0]))


@pytest.mark.parametrize("driver", ['"gaussian"', "gaussian", "'gaussian'"])
def test_ts_quantile_driver_quoted_or_bare(driver):
    f = ts_frame(x=[2.0, 3.0, 5.0, 6.0, 4.0, 10.0, 8.0])
    assert run_expr(f"ts_quantile(x, 7, driver={driver})", f)[-1] == pytest.approx(0.911855, abs=1e-5)


def test_quantile_driver_rejects_unknown():
    with pytest.raises(SemanticError, match="driver"):
        run_expr('quantile(x, driver="laplace")', cs_frame(x=[1.0, 2.0]))


def test_densify_category_is_math():
    from alpha_dsl.registry import OperatorCategory, OperatorRegistry
    assert OperatorRegistry().resolve("densify").category == OperatorCategory.MATH
