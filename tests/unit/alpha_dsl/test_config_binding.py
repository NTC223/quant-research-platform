import datetime as dt
import math
from pathlib import Path
import polars as pl
import pytest

from alpha_dsl import InMemoryFieldCatalog, analyze, compile_alpha, load_catalog_dir, parse
from alpha_dsl.errors import SemanticError
from alpha_dsl.registry import (
    ArgSpec,
    OperatorRegistry,
    OperatorSpec,
    OperatorCategory,
    _parse_positive,
    _parse_nonneg,
    _parse_real,
)
from alpha_dsl.types import ValueType as V
from alpha_engine.polars_evaluator import evaluate_artifact

CAT = InMemoryFieldCatalog({"x": V.NUMERIC_MATRIX, "y": V.NUMERIC_MATRIX, "z": V.NUMERIC_MATRIX})


def _upper(v):
    if str(v) not in ("a", "b"):
        raise ValueError("must be a or b")
    return str(v).upper()


def _registry():
    specs = {
        "vsum": OperatorSpec("vsum", (ArgSpec("x", V.NUMERIC_MATRIX), ArgSpec("y", V.NUMERIC_MATRIX),
                                      ArgSpec("filter", V.CONFIG, False)),
                             V.NUMERIC_MATRIX, OperatorCategory.MATH, variadic=True, keyword_only=("filter",)),
        "opt": OperatorSpec("opt", (ArgSpec("x", V.NUMERIC_MATRIX), ArgSpec("mode", V.CONFIG, "a", parse=_upper)),
                            V.NUMERIC_MATRIX, OperatorCategory.MATH,
                            check=lambda vals: "no B allowed" if vals["mode"] == "B" else None),
        "pick": OperatorSpec("pick", (ArgSpec("x", V.NUMERIC_MATRIX), ArgSpec("k", V.SCALAR)),
                             V.NUMERIC_MATRIX, OperatorCategory.MATH),
    }
    return OperatorRegistry(specs)


def _children(src):
    return analyze(parse(src), CAT, _registry()).final_expr.children


def test_variadic_inputs_then_keyword_only_last():
    kids = _children("vsum(x, y, z, filter=true)")
    assert [k.ref for k in kids[:3]] == ["x", "y", "z"]
    assert kids[3].literal_value is True


def test_keyword_only_gets_default_when_omitted():
    assert _children("vsum(x, y, z)")[-1].literal_value is False


def test_keyword_only_never_bound_positionally():
    kids = _children("vsum(x, y, z)")
    assert len(kids) == 4 and kids[2].ref == "z"


@pytest.mark.parametrize("src", ["vsum(x, y, filter=True)", 'vsum(x, y, filter="true")'])
def test_capitalized_and_quoted_bool(src):
    assert _children(src)[-1].literal_value is True


def test_numeric_literal_on_bool_still_rejected():
    with pytest.raises(SemanticError, match="must be one of"):
        _children("vsum(x, y, filter=1)")


@pytest.mark.parametrize("src", ['opt(x, mode="a")', "opt(x, mode=a)", "opt(x, 'a')"])
def test_quoted_and_bare_string_normalize_identically(src):
    assert _children(src)[1].literal_value == "A"


def test_parse_hook_error_is_semantic_error():
    with pytest.raises(SemanticError, match="must be a or b"):
        _children('opt(x, mode="c")')


def test_check_hook_error_is_semantic_error():
    with pytest.raises(SemanticError, match="no B allowed"):
        _children('opt(x, mode="b")')


def test_numeric_string_accepted_for_scalar_param():
    kid = _children('pick(x, "1")')[1]
    assert kid.value_type == V.SCALAR and kid.literal_value == 1


def test_non_numeric_string_rejected_for_scalar_param():
    with pytest.raises(SemanticError, match="String literal"):
        _children('pick(x, "one")')


@pytest.mark.parametrize("src", [
    'scale(close, scale="pnl_returns")', 'scale(close, longscale="close")',
    'winsorize(close, std="pnl_exec")', 'quantile(close, sigma="pnl_returns")',
    'normalize(close, limit="x")', 'hump(close, hump="close")',
    'ts_rank(close, 5, constant="close")', 'ts_scale(close, 5, constant="close")',
    'group_backfill(close, industry, 5, std="close")',
    'ts_regression(close, open, 5, rettype="abc")', 'ts_regression(close, open, 5, rettype=2.5)',
    'ts_regression(close, open, 5, rettype=10)', 'ts_regression(close, open, 5, lag=1.5)',
    'scale(close, scale=0)', 'quantile(close, sigma=0)', 'winsorize(close, std=-1)',
])
def test_numeric_config_rejects_bad_values(src):
    with pytest.raises(SemanticError):
        compile_alpha(src)


ROOT = Path(__file__).resolve().parents[3]
YAML_CAT = load_catalog_dir(ROOT / "configs" / "fields")


def test_numeric_config_accepts_numeric_string():
    res = analyze(parse('scale(close, scale="2")'))
    assert res.final_expr.children[1].literal_value == 2.0
    art = compile_alpha('scale(close, scale="2")')
    assert art is not None

    dates = [dt.date(2024, 1, 1), dt.date(2024, 1, 2)]
    df = pl.DataFrame({
        "date": [dates[0], dates[0], dates[1], dates[1]],
        "security_id": ["A", "B", "A", "B"],
        "close": [10.0, 20.0, 30.0, 40.0],
        "__basis_price": [1.0, 1.0, 1.0, 1.0],
        "__basis_split": [1.0, 1.0, 1.0, 1.0],
    })
    art_str = compile_alpha('scale(close, scale="2")', field_catalog=YAML_CAT).to_dict()
    art_direct = compile_alpha('scale(close, scale=2)', field_catalog=YAML_CAT).to_dict()
    out_id = art_str["dag"]["outputs"]["alpha.final"]
    out_str = evaluate_artifact(art_str, df)[out_id].to_list()
    out_dir = evaluate_artifact(art_direct, df)[out_id].to_list()
    assert out_str == out_dir


def test_constant_accepts_negative_literal():
    res = analyze(parse('ts_rank(close, 5, constant=-1)'))
    assert res.final_expr.children[2].literal_value == -1.0
    art = compile_alpha('ts_rank(close, 5, constant=-1)')
    assert art is not None

    dates = [dt.date(2024, 1, d) for d in range(1, 8)]
    n = len(dates)
    df = pl.DataFrame({
        "date": dates,
        "security_id": ["A"] * n,
        "close": [10.0, 12.0, 11.0, 15.0, 14.0, 16.0, 17.0],
        "__basis_price": [1.0] * n,
        "__basis_split": [1.0] * n,
    })
    art_neg = compile_alpha('ts_rank(close, 5, constant=-1)', field_catalog=YAML_CAT).to_dict()
    art_direct = compile_alpha('ts_rank(close, 5, constant=-1.0)', field_catalog=YAML_CAT).to_dict()
    out_id = art_neg["dag"]["outputs"]["alpha.final"]
    out_neg = evaluate_artifact(art_neg, df)[out_id].to_list()
    out_dir = evaluate_artifact(art_direct, df)[out_id].to_list()
    assert out_neg == out_dir
    assert any(v is not None for v in out_neg)


@pytest.mark.parametrize("bad_val", ["nan", "inf", "-inf", float("nan"), float("inf"), float("-inf")])
def test_numeric_parse_functions_reject_nan_and_inf(bad_val):
    with pytest.raises(ValueError):
        _parse_positive(bad_val)
    with pytest.raises(ValueError):
        _parse_nonneg(bad_val)
    with pytest.raises(ValueError):
        _parse_real(bad_val)


@pytest.mark.parametrize("src", [
    'scale(close, scale="nan")', 'scale(close, scale="inf")', 'scale(close, scale="-inf")',
    'normalize(close, limit="nan")', 'normalize(close, limit="inf")',
    'ts_rank(close, 5, constant="nan")', 'ts_rank(close, 5, constant="inf")',
    'ts_regression(close, open, 5, lag="inf")', 'ts_regression(close, open, 5, rettype="nan")',
])
def test_numeric_config_rejects_nan_and_inf(src):
    with pytest.raises(SemanticError):
        compile_alpha(src)



def test_valid_config_unchanged():
    res1 = analyze(parse('winsorize(close, std=4)'))
    assert res1.final_expr.children[1].literal_value == 4.0
    res2 = analyze(parse('ts_regression(close, open, 5, lag=1, rettype=2)'))
    assert res2.final_expr.children[3].literal_value == 1
    assert res2.final_expr.children[4].literal_value == 2

