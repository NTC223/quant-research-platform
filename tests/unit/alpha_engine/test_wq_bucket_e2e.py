import pytest

from alpha_dsl.errors import SemanticError
from wq_e2e import cs_frame, run_expr


def _b(expr, xs):
    return run_expr(expr, cs_frame(x=xs))


def test_range_doc_example():
    assert _b('bucket(x, range="0, 1, 0.1")', [0.05, 0.45, 0.9]) == [0.0, 4.0, 8.0]


def test_range_hidden_buckets_and_edges():
    assert _b('bucket(x, range="0,1,0.1")', [0.0, 1.0, 1.2, -0.1, 0.30000000000000004]) == \
        [-1.0, 9.0, 10.0, -1.0, 2.0]


def test_buckets_doc_example():
    assert _b('bucket(x, buckets="0.2,0.5,0.7")', [0.1, 0.3, 0.6, 0.8]) == [0.0, 1.0, 2.0, 3.0]


def test_skip_both_range():
    assert _b('bucket(x, range="0,1,0.5", skipBoth=True)', [-0.1, 0.3, 1.5]) == [None, 0.0, None]


def test_skip_begin_only_buckets():
    assert _b('bucket(x, buckets="0.2,0.5", skipBegin=true)', [0.1, 0.9]) == [None, 2.0]


def test_nan_group():
    assert _b('bucket(x, buckets="0.2,0.5,0.7", NaNGroup=True)', [None, 0.3]) == [4.0, 1.0]
    assert _b('bucket(x, range="0,1,0.5", NaNGroup=True)', [None]) == [3.0]
    assert _b('bucket(x, range="0,1,0.5")', [None]) == [None]


@pytest.mark.parametrize("expr, msg", [
    ("bucket(x)", "exactly one of range= or buckets="),
    ('bucket(x, range="0,1,0.1", buckets="0.5")', "exactly one of range= or buckets="),
    ('bucket(x, range="0,1")', "start, end, step"),
    ('bucket(x, range="0,1,0")', "step must be > 0"),
    ('bucket(x, range="1,0,0.1")', "end must be > start"),
    ('bucket(x, buckets="0.5,0.2")', "strictly increasing"),
    ("bucket(x, range_start=0, range_stop=1, range_step=0.1)", "unexpected keyword"),
])
def test_bucket_compile_errors(expr, msg):
    with pytest.raises(SemanticError, match=msg):
        _b(expr, [0.5])


def test_bucket_feeds_group_operator_wq_example():
    f = cs_frame(x=[1.0, 2.0, 3.0, 4.0], cap=[0.1, 0.15, 0.9, 0.95])
    assert run_expr('group_neutralize(x, densify(bucket(cap, range="0,1,0.5")))', f) == [-0.5, 0.5, -0.5, 0.5]
