from __future__ import annotations

import pytest

from operator_accuracy.gate import run_gate
from operator_accuracy.sources.definition import DefinitionSource

ELEMENTWISE_CS_GROUP = [
    "abs", "add", "subtract", "multiply", "divide", "inverse", "log", "max", "min", "power", "reverse",
    "sign", "signed_power", "sqrt", "and", "or", "not", "if_else", "less", "less_equal", "greater", "greater_equal", "equal",
    "not_equal", "is_nan", "densify", "rank", "zscore", "scale", "normalize", "winsorize", "quantile", "bucket", "pasteurize",
    "group_mean", "group_neutralize", "group_rank", "group_scale", "group_zscore",
]


@pytest.mark.parametrize("op", ELEMENTWISE_CS_GROUP)
def test_definition_passes_gate_part1(op: str):
    src = DefinitionSource()
    res = run_gate(src)[op]
    assert res.passed and res.checked > 0, f"Operator {op} thất bại tại gate: {res.failures}"


def test_bucket_raw_input_not_ranked():
    import datetime as dt
    import numpy as np
    import polars as pl
    from operator_accuracy.cases import OperatorCase
    from operator_accuracy.panel import make_panel

    df = pl.DataFrame({
        "date": [dt.date(2024, 1, 1)] * 3,
        "security_id": ["S0", "S1", "S2"],
        "x": [0.05, 0.45, 0.9],
        "y": [0.0] * 3,
        "g": ["G0"] * 3,
    })
    panel = make_panel(df)
    src = DefinitionSource()

    case_raw = OperatorCase(
        case_id="bucket_raw",
        operator="bucket",
        expression='bucket(x, range="0,1,0.1")',
        params={"range": "0,1,0.1"},
        kind="cross_sectional",
    )
    out_raw = src.compute(case_raw, panel).value
    assert np.array_equal(out_raw, np.array([0.0, 4.0, 8.0]))

    case_ranked = OperatorCase(
        case_id="bucket_ranked",
        operator="bucket",
        expression='bucket(rank(x), range="0,1,0.1")',
        params={"range": "0,1,0.1"},
        kind="cross_sectional",
    )
    out_ranked = src.compute(case_ranked, panel).value
    assert np.array_equal(out_ranked, np.array([-1.0, 4.0, 9.0]))


TS_SPECIAL = [
    "ts_mean", "ts_sum", "ts_std_dev", "ts_zscore", "ts_delay", "ts_delta", "ts_product", "ts_rank", "ts_arg_max",
    "ts_arg_min", "ts_count_nans", "ts_av_diff", "ts_scale", "last_diff_value", "ts_decay_linear", "ts_corr", "ts_covariance",
    "ts_regression", "ts_quantile", "ts_backfill", "kth_element", "days_from_last_change", "ts_step", "hump", "trade_when",
    "group_backfill",
]


@pytest.mark.parametrize("op", TS_SPECIAL)
def test_definition_passes_gate_part2(op: str):
    src = DefinitionSource()
    res = run_gate(src)[op]
    assert res.passed and res.checked > 0, f"Operator {op} thất bại tại gate: {res.failures}"


def test_definition_covers_every_case():
    from operator_accuracy.cases import all_cases
    src = DefinitionSource()
    unsupported = [c.case_id for c in all_cases() if not src.supports(c)]
    assert unsupported == [], f"DefinitionSource chưa hỗ trợ các case: {unsupported}"


def test_group_mean_nan_input_keeps_nan():
    import datetime as dt
    import numpy as np
    import polars as pl
    from operator_accuracy.cases import OperatorCase
    from operator_accuracy.panel import make_panel

    df = pl.DataFrame({
        "date": [dt.date(2024, 1, 1)] * 3,
        "security_id": ["S0", "S1", "S2"],
        "x": [10.0, 15.0, None],
        "y": [1.0, 1.0, 1.0],
        "g": ["G0", "G0", "G0"],
    })
    panel = make_panel(df)
    src = DefinitionSource()
    case = OperatorCase("gm_nan", "group_mean", "group_mean(x, 1, g)", {"weight": 1}, "group")
    out = src.compute(case, panel).value
    assert np.isclose(out[0], 12.0)
    assert np.isclose(out[1], 12.0)
    assert np.isnan(out[2])


