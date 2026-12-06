import pytest

from alpha_dsl import BinaryOp, Call, Identifier, ParseError, TernaryOp, UnaryOp, parse


def test_parses_assignments_and_final_expression_with_trailing_semicolon():
    program = parse("x = ts_rank(close, 20); y = rank(x); y + y;")

    assert [assignment.name for assignment in program.assignments] == ["x", "y"]
    assert isinstance(program.final_expr, BinaryOp)
    assert program.final_expr.op == "+"


def test_parses_worldquant_style_example():
    program = parse(
        """
        alpha = -group_rank(fnd2_ebitdm, industry) - group_rank(fnd2_ebitfr, industry);
        group_rank(fn_assets_fair_val_a, industry) > 0.5 ? alpha * 2 : alpha
        """
    )

    assert len(program.assignments) == 1
    assert program.assignments[0].name == "alpha"
    assert isinstance(program.final_expr, TernaryOp)


def test_final_expression_does_not_need_assignment_name():
    program = parse("-ts_rank(fn_liab_fair_val_l1_a, 252)")

    assert program.assignments == ()
    assert isinstance(program.final_expr, UnaryOp)
    assert program.final_expr.op == "-"


def test_function_call_and_identifier_are_distinct_ast_shapes():
    program = parse("rank(close)")

    assert isinstance(program.final_expr, Call)
    assert program.final_expr.name == "rank"
    assert isinstance(program.final_expr.args[0], Identifier)


def test_operator_precedence_and_power_associativity():
    program = parse("a + b * c ** d ** e")

    root = program.final_expr
    assert isinstance(root, BinaryOp)
    assert root.op == "+"
    assert isinstance(root.right, BinaryOp)
    assert root.right.op == "*"
    assert isinstance(root.right.right, BinaryOp)
    assert root.right.right.op == "**"
    assert isinstance(root.right.right.right, BinaryOp)
    assert root.right.right.right.op == "**"


def test_ternary_is_right_associative():
    program = parse("a > 0 ? b : c > 0 ? d : e")

    root = program.final_expr
    assert isinstance(root, TernaryOp)
    assert isinstance(root.false_expr, TernaryOp)


def test_assignment_requires_semicolon():
    with pytest.raises(ParseError):
        parse("x = close rank(x)")


def test_rejects_expression_after_final_expression():
    with pytest.raises(ParseError):
        parse("rank(close); rank(volume)")


def test_chained_comparison_parses_left_associative():
    program = parse("close < volume < vwap")
    call = program.final_expr
    assert isinstance(call, BinaryOp)
    assert call.op == "<"
    assert isinstance(call.left, BinaryOp)
    assert call.left.op == "<"


def test_parses_named_keyword_argument_in_call():
    program = parse("add(close, volume, filter=true)")
    call = program.final_expr
    assert call.name == "add"
    assert len(call.args) == 2
    assert call.kwargs["filter"].name == "true"


def test_positional_and_keyword_can_mix():
    program = parse("rank(close, rate=0)")
    call = program.final_expr
    assert len(call.args) == 1
    assert call.kwargs["rate"].value == 0


def test_rejects_duplicate_keyword_argument():
    with pytest.raises(ParseError, match="Duplicate keyword argument"):
        parse("add(close, volume, filter=true, filter=false)")


def test_rejects_positional_argument_after_keyword_argument():
    with pytest.raises(ParseError, match="Positional argument cannot follow a keyword argument"):
        parse("add(close, filter=true, volume)")
