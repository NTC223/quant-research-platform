import pytest

from operator_accuracy.cases import all_cases, in_scope_operators, smoke_cases
from operator_accuracy.engine_runner import run_case


def test_every_in_scope_operator_has_case_and_one_smoke():
    ops = set(in_scope_operators())
    assert "vec_sum" not in ops and len(ops) >= 63
    assert ops <= {c.operator for c in all_cases()}
    smoke = [c.operator for c in smoke_cases()]
    assert sorted(smoke) == sorted(ops)


def test_params_match_expression():
    for c in all_cases():
        for k, v in c.params.items():
            if k == "n_args":
                continue
            s = str(v).lower() if isinstance(v, bool) else str(v)
            assert s in c.expression, (c.case_id, k, v)


def test_case_ids_unique():
    ids = [c.case_id for c in all_cases()]
    assert len(ids) == len(set(ids))


def test_every_case_compiles_and_runs():
    synthetic = pytest.importorskip("operator_accuracy.datasets.synthetic")
    build_scenario = synthetic.build_scenario
    p = build_scenario("rw_clean", n_symbols=6, n_days=70)
    for c in all_cases():
        out = run_case(c, p)
        assert out.shape == (p.n_rows,), c.case_id
