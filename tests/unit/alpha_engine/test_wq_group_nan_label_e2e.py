import pytest

from alpha_dsl.types import ValueType
from wq_e2e import cs_frame, run_expr

FIELDS = {"x": ValueType.NUMERIC_MATRIX, "w": ValueType.NUMERIC_MATRIX, "g": ValueType.GROUP_FIELD}


def _frame():
    return cs_frame(x=[1.0, 2.0, 3.0, 10.0, 20.0], w=[1.0] * 5, g=["a", "a", "b", None, None])


@pytest.mark.parametrize("expr", [
    "group_neutralize(x, g)", "group_rank(x, g)", "group_zscore(x, g)",
    "group_scale(x, g)", "group_mean(x, w, g)",
])
def test_null_group_label_gives_null(expr):
    out = run_expr(expr, _frame(), FIELDS)
    assert out[3:] == [None, None]
    assert out[0] is not None


def test_bucket_skipboth_excludes_instead_of_pooling():
    out = run_expr('group_neutralize(x, bucket(x, buckets="1.5,2.5", skipBoth=true))', _frame(), FIELDS)
    assert out == [None, 0.0, None, None, None]
