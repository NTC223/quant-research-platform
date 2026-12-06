from pathlib import Path

import pytest

from alpha_dsl import SemanticError, compile_alpha, load_catalog_dir
from alpha_dsl.basis import LOOKBACK_EXTRA_ARGS
from alpha_dsl.registry import OperatorRegistry, MIN_WINDOW_2
from alpha_dsl.types import ValueType

ROOT = Path(__file__).resolve().parents[3]
CATALOG = load_catalog_dir(ROOT / "configs" / "fields")
REGISTRY = OperatorRegistry()

EXCLUDED: dict[str, str] = {}

_OPERAND = {ValueType.NUMERIC_MATRIX: "close", ValueType.GROUP_FIELD: "industry", ValueType.SCALAR: "1"}


def _lookback_ops() -> list[str]:
    return sorted(n for n in REGISTRY.names() if REGISTRY.resolve(n).lookback_arg_index is not None)


def _call(name: str, window: str, keyword: bool) -> str:
    spec = REGISTRY.resolve(name)
    args = [a for a in spec.args if a.name not in spec.keyword_only]
    win_arg = args[spec.lookback_arg_index]
    parts: list[str] = []
    use_kw = False
    for arg in args:
        if arg is win_arg:
            text = window
            use_kw = keyword
        elif arg.has_default:
            continue
        else:
            if arg.value_type not in _OPERAND:
                raise AssertionError(f"{name}: không dựng được tham số '{arg.name}' kiểu {arg.value_type}")
            text = _OPERAND[arg.value_type]
        parts.append(f"{arg.name}={text}" if use_kw else text)
    return f"{name}({', '.join(parts)})"


def test_registry_lookback_operators_are_not_empty_and_exclusions_are_real() -> None:
    assert _lookback_ops()
    assert set(EXCLUDED) <= set(_lookback_ops())


@pytest.mark.parametrize("name", [n for n in _lookback_ops() if n not in EXCLUDED])
@pytest.mark.parametrize("keyword", [False, True], ids=["positional", "keyword"])
def test_non_literal_lookback_is_rejected_and_literal_compiles(name: str, keyword: bool) -> None:
    arg_name = REGISTRY.resolve(name).args[REGISTRY.resolve(name).lookback_arg_index].name
    with pytest.raises(SemanticError, match=rf"{name}.*'{arg_name}'.*literal"):
        compile_alpha(_call(name, "2 + 3", keyword), field_catalog=CATALOG)
    art = compile_alpha(_call(name, "5", keyword), field_catalog=CATALOG).to_dict()
    assert art["dependencies"]["lookback_days"] >= 5


def test_negative_and_float_integer_window_keep_working_or_fail_loudly() -> None:
    compile_alpha("ts_mean(close, 5.0)", field_catalog=CATALOG)
    with pytest.raises(SemanticError):
        compile_alpha("ts_mean(close, -(-5))", field_catalog=CATALOG)


@pytest.mark.parametrize("keyword", [False, True], ids=["positional", "keyword"])
def test_extra_lookback_parameters_must_be_literal(keyword: bool) -> None:
    assert "ts_regression" in LOOKBACK_EXTRA_ARGS
    lag = "lag=1 + 2" if keyword else "1 + 2"
    with pytest.raises(SemanticError, match="lag"):
        compile_alpha(f"ts_regression(close, open, 5, {lag})", field_catalog=CATALOG)
    compile_alpha("ts_regression(close, open, 5, lag=3)" if keyword else "ts_regression(close, open, 5, 3)",
                  field_catalog=CATALOG)


VARIABLE_PAIRS = [
    ("d = 5; ts_mean(close, d)", "ts_mean(close, 5)"),
    ("a = 5; d = a; ts_mean(close, d)", "ts_mean(close, 5)"),
    ("d = 5; ts_av_diff(close, d)", "ts_av_diff(close, 5)"),
    ("d = 5; ts_regression(close, open, d, lag=3)", "ts_regression(close, open, 5, lag=3)"),
    ("d = 5; ts_regression(close, open, d, 3)", "ts_regression(close, open, 5, 3)"),
]


def _by_id(art: dict) -> dict:
    return {n["id"]: n for n in art["dag"]["nodes"]}


@pytest.mark.parametrize("variable_form, literal_form", VARIABLE_PAIRS)
def test_variable_bound_to_literal_window_equals_literal_spelling(variable_form: str, literal_form: str) -> None:
    v = compile_alpha(variable_form, field_catalog=CATALOG).to_dict()
    lit = compile_alpha(literal_form, field_catalog=CATALOG).to_dict()
    assert v["dependencies"]["lookback_days"] == lit["dependencies"]["lookback_days"] > 0
    assert v["dag"]["outputs"]["alpha.final"] == lit["dag"]["outputs"]["alpha.final"]
    assert _by_id(v) == _by_id(lit)
    assert v["basis"] == lit["basis"]


@pytest.mark.parametrize("source", ["d = 2 + 3; ts_mean(close, d)", "d = -5; ts_mean(close, d)", "d = close; ts_mean(close, d)",
                                    "a = 2 + 3; d = a; ts_av_diff(close, d)"])
def test_variable_bound_to_a_non_literal_window_is_rejected(source: str) -> None:
    with pytest.raises(SemanticError):
        compile_alpha(source, field_catalog=CATALOG)


@pytest.mark.parametrize("source", ["k = 3; ts_regression(close, open, 5, lag=k)", "k = 3; ts_regression(close, open, 5, k)"])
def test_variable_as_lag_is_rejected_because_config_params_do_not_read_the_symbol_table(source: str) -> None:
    with pytest.raises(SemanticError, match="lag"):
        compile_alpha(source, field_catalog=CATALOG)


@pytest.mark.parametrize("src", ["ts_mean(close, 0)", "ts_delay(close, 0)", "ts_delta(close, 0)",
                                 "ts_decay_linear(close, 0)", "ts_backfill(close, 0)"])
def test_window_zero_rejected(src: str) -> None:
    with pytest.raises(SemanticError, match="positive integer"):
        compile_alpha(src, field_catalog=CATALOG)


@pytest.mark.parametrize("op", sorted(MIN_WINDOW_2))
def test_window_one_rejected_for_stat_ops(op: str) -> None:
    src = f"{op}(close, open, 1)" if op in {"ts_corr", "ts_covariance", "ts_regression"} else f"{op}(close, 1)"
    with pytest.raises(SemanticError, match=">= 2"):
        compile_alpha(src, field_catalog=CATALOG)


def test_window_one_still_allowed_for_ts_mean() -> None:
    art = compile_alpha("ts_mean(close, 1)", field_catalog=CATALOG).to_dict()
    assert art["dependencies"]["lookback_days"] == 1


def test_registry_descriptions_match_engine() -> None:
    cov_desc = REGISTRY.resolve("ts_covariance").description
    div_desc = REGISTRY.resolve("divide").description
    rank_desc = REGISTRY.resolve("ts_rank").description

    assert "ddof=0" not in cov_desc
    assert "NaN" not in div_desc and "0" in div_desc
    assert "(d-1)" not in rank_desc

