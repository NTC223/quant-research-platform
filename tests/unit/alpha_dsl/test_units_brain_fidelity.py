import pytest

from alpha_dsl import FieldSpec, InMemoryFieldCatalog, OperatorRegistry, SemanticError, ValueType, analyze, parse
from alpha_dsl.units import check_units

_UNITS = {
    "close": "CSPrice:1", "open": "CSPrice:1", "high": "CSPrice:1", "low": "CSPrice:1",
    "vwap": "CSPrice:1", "returns": "CSPrice:1", "dividend": "CSPrice:1",
    "volume": "CSPrice:1,CSShare:1", "adv20": "CSPrice:1,CSShare:1", "cap": "CSPrice:1,CSShare:1",
    "sharesout": "CSShare:1", "eps": "CSShare:-1", "bookvalue_ps": "CSShare:-1",
    "sales": None, "assets": None, "debt": None, "equity": None, "liabilities": None,
    "operating_income": None, "cashflow_op": None, "split": None,
}
CATALOG = InMemoryFieldCatalog({
    **{n: FieldSpec(n, ValueType.NUMERIC_MATRIX, dsl_unit=u) for n, u in _UNITS.items()},
    "industry": FieldSpec("industry", ValueType.GROUP_FIELD),
})
REGISTRY = OperatorRegistry()

P, PS, E, TP = "CSPrice:1", "CSPrice:1,CSShare:1", "", "TSPrice:1"


def W(op, i, exp, fnd):
    return f'Incompatible unit for input of "{op}" at index {i}, expected "Unit[{exp}]", found "Unit[{fnd}]"'


CASES = [
    ("#1", "close - open", []),
    ("#2", "close - volume", [W("subtract", 1, P, PS)]),
    ("#3", "volume + close", [W("add", 1, PS, P)]),
    ("#4", "close - cap", [W("subtract", 1, P, PS)]),
    ("#5", "close - sales", [W("subtract", 1, P, E)]),
    ("#6", "close - eps", [W("subtract", 1, P, "CSShare:-1")]),
    ("#7", "volume - adv20", []),
    ("#8", "close - vwap", []),
    ("#9", "close - 1", [W("subtract", 1, P, E)]),
    ("#10", "returns - 1", [W("subtract", 1, P, E)]),
    ("#11", "close * volume", []),
    ("#12", "close / volume", []),
    ("#13", "close * volume - cap", [W("subtract", 1, "CSPrice:2,CSShare:1", PS)]),
    ("#14", "close / close - returns", [W("subtract", 1, E, P)]),
    ("#15", "power(close, 2) - close", [W("power", 0, E, P), W("subtract", 1, E, P)]),
    ("#16", "close > volume", [W("greater", 1, P, PS)]),
    ("#17", "close > 10", [W("greater", 1, P, E)]),
    ("#18", "if_else(close > open, close, volume)", [W("if_else", 2, P, PS)]),
    ("#19", "close > open ? 1 : volume", [W("if_else", 2, E, PS)]),
    ("#20", "ts_mean(close, 5) - volume", [W("subtract", 1, TP, PS)]),
    ("#21", "ts_delta(close, 5) - volume", [W("subtract", 1, TP, PS)]),
    ("#22", "rank(close) - rank(volume)", []),
    ("#23", "zscore(close) - volume", [W("subtract", 1, E, PS)]),
    ("#24", "ts_rank(close, 10) - volume", [W("subtract", 1, E, PS)]),
    ("#25", "ts_corr(close, volume, 20) - returns", [W("subtract", 1, E, P)]),
    ("#26", "ts_std_dev(close, 20) - volume", [W("subtract", 1, TP, PS)]),
    ("#27", "abs(close) - volume", [W("subtract", 1, P, PS)]),
    ("#28", "group_neutralize(close, industry) - volume", [W("subtract", 1, P, PS)]),
    ("#29", "scale(close) - volume", [W("subtract", 1, E, PS)]),
    ("#30", "max(close, volume)", [W("max", 1, P, PS)]),
    ("#31", "a = close; b = volume; a - b", [W("subtract", 1, P, PS)]),
    ("#32", "a = close - volume; rank(a)", [W("subtract", 1, P, PS)]),
    ("#33", "(close - volume) - close", [W("subtract", 1, P, PS), W("subtract", 1, E, P)]),
    ("#34", "(close > open) - 1", []),
    ("#35", "if_else(close, 1, 2)", []),
    ("#36", "close * 2 - close", []),
    ("#37", "-close - volume", [W("subtract", 1, P, PS)]),
    ("#38", "returns - close", []),
    ("#39a", "close < volume", [W("less", 1, P, PS)]),
    ("#39b", "close <= volume", [W("less_equal", 1, P, PS)]),
    ("#39c", "close >= volume", [W("greater_equal", 1, P, PS)]),
    ("#39d", "close == volume", [W("equal", 1, P, PS)]),
    ("#39e", "close != volume", [W("not_equal", 1, P, PS)]),
    ("#41", "ts_mean(close, 5) - close", []),
    ("#42", "ts_mean(volume, 5) - cap", []),
    ("#43", "close - ts_delay(close, 1)", []),
    ("#44", "ts_delta(close, 5) / close - 1", []),
    ("#45a", "ts_sum(close, 5) - 1", [W("subtract", 1, TP, E)]),
    ("#45b", "ts_decay_linear(close, 5) - 1", [W("subtract", 1, TP, E)]),
    ("#45c", "ts_delay(close, 1) - 1", [W("subtract", 1, TP, E)]),
    ("#46a", "log(close) - 1", [W("log", 0, E, P)]),
    ("#46b", "sign(close) - 1", []),
    ("#47", "group_rank(close, industry) - 1", []),
    ("#48", "ts_mean(rank(close), 5) - 1", []),
    ("#49", "sqrt(close) - 1", [W("sqrt", 0, E, P)]),
    ("#50", "signed_power(close, 2) - 1", [W("subtract", 1, P, E)]),
    ("#51", "inverse(close) - 1", [W("subtract", 1, "CSPrice:-1", E)]),
    ("#52", "min(close, volume)", [W("min", 1, P, PS)]),
    ("#53", "winsorize(close) - 1", [W("subtract", 1, P, E)]),
    ("#54", "normalize(close) - 1", []),
    ("#55", "ts_covariance(close, volume, 20) - 1", [W("subtract", 1, "TSPrice:2,TSShare:1", E)]),
    ("#56", "ts_product(close, 5) - 1", [W("ts_product", 0, E, P)]),
    ("#57", "ts_regression(close, volume, 20) - 1", [W("ts_regression", 1, TP, PS)]),
    ("#58", "ts_backfill(close, 5) - 1", [W("subtract", 1, TP, E)]),
    ("#59", "kth_element(close, 5, k=1) - 1", [W("subtract", 1, TP, E)]),
    ("#60", "hump(close) - 1", [W("hump", 0, E, P)]),
    ("#61", "trade_when(close > open, close, -1) - 1", [W("subtract", 1, P, E)]),
    ("#62", "if_else(close > open, close, volume) - close", [W("if_else", 2, P, PS), W("subtract", 1, E, P)]),
    ("#63", "a = close - volume; a + a", [W("subtract", 1, P, PS)]),
    ("#64", "ts_delta(close, 5) * close - 1", [W("subtract", 1, "CSPrice:1,TSPrice:1", E)]),
    ("#65", "ts_regression(close, open, 20) - 1", [W("subtract", 1, TP, E)]),
    ("#66", "ts_zscore(close, 20) - 1", []),
    ("#67", "ts_av_diff(close, 20) - 1", [W("subtract", 1, TP, E)]),
    ("#68", "ts_delta(close, 5) / close - volume", [W("subtract", 1, "CSPrice:-1,TSPrice:1", PS)]),
    ("#76", "volume - sharesout", [W("subtract", 1, PS, "CSShare:1")]),
    ("#77", "volume / sharesout - 1", [W("subtract", 1, P, E)]),
    ("F1", "sharesout - 1", [W("subtract", 1, "CSShare:1", E)]),
    ("F2", "assets - 1", []),
    ("F3", "debt - 1", []),
    ("F4", "equity - 1", []),
    ("F5", "liabilities - 1", []),
    ("F6", "operating_income - 1", []),
    ("F7", "cashflow_op - 1", []),
    ("F8", "bookvalue_ps - 1", [W("subtract", 1, "CSShare:-1", E)]),
    ("F9", "dividend - 1", [W("subtract", 1, P, E)]),
    ("F10", "split - 1", []),
    ("F11a", "high - 1", [W("subtract", 1, P, E)]),
    ("F11b", "low - 1", [W("subtract", 1, P, E)]),
]


def _messages(source):
    resolved = analyze(parse(source), CATALOG, REGISTRY)
    return [w["message"] for w in check_units(resolved, CATALOG)]


@pytest.mark.parametrize("case,source,expected", CASES, ids=[c[0] for c in CASES])
def test_matches_brain_verbatim(case, source, expected):
    assert _messages(source) == expected


def test_group_in_arithmetic_is_still_a_semantic_error():
    with pytest.raises(SemanticError):
        analyze(parse("industry + 1"), CATALOG, REGISTRY)


def test_variadic_subtract_folds_left_to_right_suy():
    assert _messages("subtract(close, volume, open)") == [W("subtract", 1, P, PS), W("subtract", 1, E, P)]
