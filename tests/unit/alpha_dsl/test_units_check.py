import pytest

from alpha_dsl import FieldSpec, InMemoryFieldCatalog, OperatorRegistry, ValueType, analyze, parse
from alpha_dsl.units import RULES, check_units

CATALOG = InMemoryFieldCatalog({
    "close": FieldSpec("close", ValueType.NUMERIC_MATRIX, dsl_unit="CSPrice:1"),
    "volume": FieldSpec("volume", ValueType.NUMERIC_MATRIX, dsl_unit="CSPrice:1,CSShare:1"),
    "industry": FieldSpec("industry", ValueType.GROUP_FIELD),
})
REGISTRY = OperatorRegistry()
_SPECIAL = {"bucket": 'bucket(close, range="0,1,0.1")'}


def _call(spec, mats):
    if spec.name in _SPECIAL:
        return _SPECIAL[spec.name]
    it, parts = iter(mats), []
    for a in spec.args:
        if a.name in spec.keyword_only or (a.has_default and a.value_type == ValueType.CONFIG):
            continue
        parts.append({ValueType.NUMERIC_MATRIX: next(it, "close"), ValueType.SCALAR: "5",
                      ValueType.GROUP_FIELD: "industry"}[a.value_type])
    return f"{spec.name}({', '.join(parts)})"


def _check(source):
    return check_units(analyze(parse(source), CATALOG, REGISTRY), CATALOG)


def test_rules_cover_registry_exactly():
    assert set(RULES) == REGISTRY.names()


@pytest.mark.parametrize("name", sorted(OperatorRegistry().names()))
@pytest.mark.parametrize("mats", [("close", "close", "close"), ("close", "volume", "close")])
def test_every_operator_runs_without_crash(name, mats):
    warnings = _check(_call(REGISTRY.resolve(name), list(mats)))
    assert isinstance(warnings, list)


def test_warning_shape_and_span_points_at_mismatched_input():
    [w] = _check("close - volume")
    assert set(w) == {"code", "severity", "op", "index", "expected", "found", "message", "span"}
    assert (w["code"], w["severity"], w["op"], w["index"]) == ("UNIT_MISMATCH", "warning", "subtract", 1)
    assert w["span"]["line"] == 1 and w["span"]["column"] == 9


def test_group_variable_does_not_crash_or_warn():
    assert _check('g = bucket(close, range="0,1,0.1"); group_rank(close, g)') == []


@pytest.mark.parametrize("rettype", [2, 6])
def test_ts_regression_non_default_rettype_is_dimensionless(rettype):
    assert _check(f"ts_regression(close, close, 20, rettype={rettype}) - 1") == []


_RET = "returns" if CATALOG.resolve("returns") else "close"


@pytest.mark.parametrize("expr", [
    "close - nan",
    "nan - close",
    "close + nan",
    "close / nan",
    "nan / close",
    "close > nan",
    f"if_else({_RET} > 0, close, nan)",
    "if_else(close > 1, nan, close)",
    "x = nan; close - x;",
    "nan - nan",
])
def test_nan_operations_compile_without_nan_warning(expr):
    warnings = _check(expr)
    assert not any(w["op"] == "if_else" for w in warnings)
    if "if_else" not in expr:
        assert warnings == []


def test_close_minus_one_warns():
    [w] = _check("close - 1")
    assert (w["op"], w["expected"], w["found"]) == ("subtract", "Unit[CSPrice:1]", "Unit[]")


def test_assignment_only_program_is_checked():
    assert [w["op"] for w in _check("alpha = close - volume;")] == ["subtract"]


@pytest.mark.parametrize("expr", [
    "max(close, nan, close)",
    "max(nan, close, close)",
    "max(nan, close)",
    "close + nan + close",
    "add(nan, close, close)",
    "add(close, nan, close)",
    "nan - nan",
    "if_else(close > close, close, nan)",
])
def test_nan_inputs_produce_no_warnings(expr):
    assert _check(expr) == []


def test_add_close_nan_volume_warns_at_index_one():
    [w] = _check("add(close, nan, volume)")
    assert (w["op"], w["index"], w["expected"], w["found"]) == (
        "add",
        1,
        "Unit[CSPrice:1]",
        "Unit[CSPrice:1,CSShare:1]",
    )


def test_max_close_nan_volume_warns_at_original_position():
    [w] = _check("max(close, nan, volume)")
    assert (w["op"], w["index"], w["expected"], w["found"]) == (
        "max",
        2,
        "Unit[CSPrice:1]",
        "Unit[CSPrice:1,CSShare:1]",
    )


def test_power_close_volume_gives_two_warnings():
    warnings = _check("power(close, volume)")
    assert len(warnings) == 2
    assert (warnings[0]["index"], warnings[0]["expected"], warnings[0]["found"]) == (
        0,
        "Unit[]",
        "Unit[CSPrice:1]",
    )
    assert (warnings[1]["index"], warnings[1]["expected"], warnings[1]["found"]) == (
        1,
        "Unit[]",
        "Unit[CSPrice:1,CSShare:1]",
    )


def test_power_close_two_gives_one_warning():
    [w] = _check("power(close, 2)")
    assert (w["op"], w["index"], w["expected"], w["found"]) == (
        "power",
        0,
        "Unit[]",
        "Unit[CSPrice:1]",
    )


def test_power_close_nan_gives_one_warning():
    [w] = _check("power(close, nan)")
    assert (w["op"], w["index"], w["expected"], w["found"]) == (
        "power",
        0,
        "Unit[]",
        "Unit[CSPrice:1]",
    )


def test_power_two_close_gives_one_warning():
    [w] = _check("power(2, close)")
    assert (w["op"], w["index"], w["expected"], w["found"]) == (
        "power",
        1,
        "Unit[]",
        "Unit[CSPrice:1]",
    )


@pytest.mark.parametrize("expr", [
    "ts_product(rank(close), 5)",
    "log(rank(close))",
])
def test_unitless_ops_with_dimensionless_inputs_no_warnings(expr):
    assert _check(expr) == []

