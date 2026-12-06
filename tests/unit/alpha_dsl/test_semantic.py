import pytest

from alpha_dsl import InMemoryFieldCatalog, SemanticError, ValueType, analyze, parse
from alpha_dsl.fields import FieldSpec


def analyze_source(source, fields=None):
    return analyze(parse(source), InMemoryFieldCatalog(fields) if fields else None)


def test_resolves_fields_variables_and_dependencies():
    resolved = analyze_source(
        "alpha = -group_rank(fnd2_ebitdm, industry) - group_rank(fnd2_ebitfr, industry);"
        "group_rank(fn_assets_fair_val_a, industry) > 0.5 ? alpha * 2 : alpha"
    )

    assert resolved.fields == frozenset({"fnd2_ebitdm", "fnd2_ebitfr", "fn_assets_fair_val_a", "industry"})
    assert resolved.final_expr.value_type == ValueType.NUMERIC_MATRIX
    assert resolved.lookback_days == 0


def test_rejects_non_integer_lookback_argument():
    with pytest.raises(SemanticError, match="positive integer"):
        analyze_source("ts_mean(close, 5.7)")


def _negate_literal(node, target):
    import dataclasses
    from alpha_dsl.ast import NumberLiteral
    if isinstance(node, NumberLiteral) and node.value == target:
        return dataclasses.replace(node, value=-target)
    if isinstance(node, tuple):
        return tuple(_negate_literal(n, target) for n in node)
    if isinstance(node, dict):
        return {k: _negate_literal(v, target) for k, v in node.items()}
    if dataclasses.is_dataclass(node):
        return dataclasses.replace(node, **{f.name: _negate_literal(getattr(node, f.name), target)
                                            for f in dataclasses.fields(node) if f.init})
    return node


@pytest.mark.parametrize("source,target", [("ts_delay(close, 7)", 7), ("ts_mean(close, 7)", 7)])
def test_rejects_negative_lookback_literal(source, target):
    with pytest.raises(SemanticError, match="positive integer"):
        analyze(_negate_literal(parse(source), target))


def test_rejects_negative_extra_lookback_literal():
    with pytest.raises(SemanticError, match=">= 0"):
        analyze(_negate_literal(parse("ts_regression(close, open, 5, lag=7)"), 7))


def test_lookback_accumulates_across_nested_operators_in_program():
    resolved = analyze_source("x = ts_rank(close, 20); ts_corr(x, volume, 252)")

    assert resolved.fields == frozenset({"close", "volume"})
    assert resolved.lookback_days == 272


@pytest.mark.parametrize(
    "source",
    [
        "close = volume; close",
        "industry = close; industry",
    ],
)
def test_rejects_assignment_that_overwrites_field_name(source):
    with pytest.raises(SemanticError, match="overwrites a field name"):
        analyze_source(source)


def test_rejects_duplicate_assignment():
    with pytest.raises(SemanticError, match="Duplicate assignment"):
        analyze_source("x = close; x = volume; x")


def test_variable_names_are_case_insensitive():
    resolved = analyze_source(
        "Event = volume > adv20; alpha_1 = 2 * (-ts_delta(close, 3)); "
        "alpha_2 = (-ts_delta(close, 3)); if_else(event, alpha_1, alpha_2)"
    )
    assert resolved.final_expr is not None


def test_rejects_duplicate_assignment_case_insensitive():
    with pytest.raises(SemanticError, match="Duplicate assignment"):
        analyze_source("x = close; X = volume; x")


def test_rejects_unresolved_identifier():
    with pytest.raises(SemanticError, match="Unresolved identifier"):
        analyze_source("unknown_field + close")


def test_rejects_unknown_operator():
    with pytest.raises(SemanticError, match="Unknown operator"):
        analyze_source("mystery(close)")


def test_rejects_wrong_operator_arity():
    with pytest.raises(SemanticError, match="missing required argument"):
        analyze_source("group_rank(close)")


def test_rejects_group_rank_with_numeric_group_argument():
    with pytest.raises(SemanticError, match="expects GROUP_FIELD"):
        analyze_source("group_rank(close, volume)")


def test_rejects_logical_operator_on_non_numeric():
    with pytest.raises(SemanticError, match="requires numeric operands"):
        analyze_source("industry and close")


def test_accepts_logical_operator_on_numeric_matrices():
    resolved = analyze_source("close and volume")
    assert resolved.final_expr.value_type == ValueType.NUMERIC_MATRIX


def test_accepts_logical_operator_on_comparison_masks():
    resolved = analyze_source("close > 0 and volume > 0")

    assert resolved.final_expr.value_type == ValueType.NUMERIC_MATRIX


def test_accepts_comparison_between_group_fields_and_returns_numeric_matrix():
    resolved = analyze_source("industry == sector")
    assert resolved.final_expr.value_type == ValueType.NUMERIC_MATRIX


def test_rejects_comparison_between_group_field_and_scalar():
    with pytest.raises(SemanticError, match="requires compatible operands"):
        analyze_source("industry == 1")


def test_accepts_ternary_with_numeric_condition():
    resolved = analyze_source("close ? volume : vwap")
    assert resolved.final_expr.value_type == ValueType.NUMERIC_MATRIX


def test_rejects_ternary_condition_that_is_not_numeric():
    with pytest.raises(SemanticError, match="Ternary condition must be numeric"):
        analyze_source("industry ? volume : vwap")


def test_rejects_incompatible_ternary_branches():
    with pytest.raises(SemanticError, match="branches must have compatible types"):
        analyze_source("close > 0 ? industry : close")


def test_custom_in_memory_field_catalog_can_drive_field_types():
    resolved = analyze_source(
        "group_rank(custom_metric, custom_group)",
        {
            "custom_metric": FieldSpec("custom_metric", ValueType.NUMERIC_MATRIX),
            "custom_group": FieldSpec("custom_group", ValueType.GROUP_FIELD),
        },
    )

    assert resolved.fields == frozenset({"custom_metric", "custom_group"})
    assert resolved.final_expr.value_type == ValueType.NUMERIC_MATRIX


def test_binds_default_when_argument_omitted():
    resolved = analyze_source("add(close, volume)")
    assert resolved.final_expr.value_type == ValueType.NUMERIC_MATRIX
    assert len(resolved.final_expr.children) == 3
    assert resolved.final_expr.children[2].value_type == ValueType.CONFIG
    assert resolved.final_expr.children[2].literal_value is False


def test_named_argument_overrides_default():
    resolved = analyze_source("add(close, volume, filter=true)")
    assert resolved.final_expr.children[2].literal_value is True


def test_rejects_unknown_keyword_argument():
    with pytest.raises(SemanticError, match="unexpected keyword"):
        analyze_source("add(close, volume, bogus=true)")


def test_rejects_positional_and_named_for_same_argument():
    with pytest.raises(SemanticError, match="multiple values"):
        analyze_source("rank(close, 2, rate=2)")


def test_rejects_too_many_positional_arguments():
    with pytest.raises(SemanticError, match="takes at most 2 positional arguments, got 3"):
        analyze_source("rank(close, 2, 3)")


def test_rejects_config_argument_value_not_in_allowed_set():
    with pytest.raises(SemanticError, match=r"must be one of \[False, True\]"):
        analyze_source("add(close, volume, filter=bogus)")


def test_rejects_non_identifier_expression_in_config_argument_slot():
    with pytest.raises(SemanticError, match="must be a literal"):
        analyze_source("add(close, volume, filter=rank(close))")


def test_accepts_config_argument_true_and_false():
    resolved_true = analyze_source("add(close, volume, filter=true)")
    resolved_false = analyze_source("add(close, volume, filter=false)")
    assert resolved_true.final_expr.children[2].literal_value is True
    assert resolved_false.final_expr.children[2].literal_value is False


def test_accepts_numeric_config_argument_by_keyword():
    resolved = analyze_source("rank(close, rate=0)")
    assert resolved.final_expr.children[1].value_type == ValueType.CONFIG
    assert resolved.final_expr.children[1].literal_value == 0


def test_accepts_numeric_config_argument_positionally():
    resolved = analyze_source("rank(close, 0)")
    assert resolved.final_expr.children[1].literal_value == 0


def test_accepts_numeric_config_argument_for_winsorize_std():
    resolved = analyze_source("winsorize(returns, std=2)")
    assert resolved.final_expr.children[1].literal_value == 2


def test_accepts_numeric_config_argument_for_scale():
    resolved = analyze_source("scale(close, scale=3)")
    assert resolved.final_expr.children[1].literal_value == 3


def test_rejects_numeric_literal_for_boolean_config_argument():
    with pytest.raises(SemanticError, match=r"must be one of \[False, True\]"):
        analyze_source("add(close, volume, filter=1)")
    with pytest.raises(SemanticError, match=r"must be one of \[False, True\]"):
        analyze_source("add(close, volume, filter=2)")


def test_bucket_returns_a_group_field_so_densify_and_group_operators_accept_it():
    resolved = analyze_source('bucket(rank(close), range="0,1,0.1")')
    assert resolved.final_expr.value_type == ValueType.GROUP_FIELD

    assert analyze_source('densify(bucket(rank(close), range="0,1,0.1"))').final_expr.value_type == ValueType.GROUP_FIELD
    assert analyze_source('group_rank(close, bucket(rank(close), range="0,1,0.1"))').final_expr.value_type == ValueType.NUMERIC_MATRIX
    assert analyze_source('group_zscore(close, densify(bucket(rank(close), range="0,1,0.1")))').final_expr.value_type == ValueType.NUMERIC_MATRIX


def test_lookback_accumulates_through_nested_time_series_operators():
    resolved = analyze_source("ts_mean(ts_delta(close, 5), 20)")
    assert resolved.lookback_days == 25


def test_lookback_takes_max_across_siblings_not_sum():
    resolved = analyze_source("add(ts_mean(close, 20), ts_mean(close, 10))")
    assert resolved.lookback_days == 20


def test_lookback_of_leaf_is_zero_and_does_not_raise():
    resolved = analyze_source("close")
    assert resolved.lookback_days == 0


def test_lookback_accumulates_across_variable_assignment():
    resolved = analyze_source("x = ts_delta(close, 5); ts_mean(x, 20)")
    assert resolved.lookback_days == 25

