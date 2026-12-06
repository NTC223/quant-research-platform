import pytest

from alpha_dsl import parse, analyze, InMemoryFieldCatalog
from alpha_dsl.ast import BinaryOp, Call, StringLiteral, UnaryOp
from alpha_dsl.errors import SemanticError, TokenizeError
from alpha_dsl.tokenizer import TokenType, tokenize
from alpha_dsl.types import ValueType

CATALOG = InMemoryFieldCatalog({"x": ValueType.NUMERIC_MATRIX, "y": ValueType.NUMERIC_MATRIX})


@pytest.mark.parametrize("src", ['"NaN 0"', "'NaN 0'"])
def test_string_literal_both_quote_styles(src):
    tok = tokenize(src)[0]
    assert tok.type == TokenType.STRING and tok.value == "NaN 0"


def test_unterminated_string_is_tokenize_error():
    with pytest.raises(TokenizeError, match="Unterminated string"):
        tokenize('rank(x, "abc)')


def test_caret_is_power_and_right_associative():
    expr = parse("x ^ 2 ^ 3").final_expr
    assert isinstance(expr, BinaryOp) and expr.op == "**"
    assert isinstance(expr.right, BinaryOp) and expr.right.op == "**"


@pytest.mark.parametrize("name", ["and", "or"])
def test_and_or_function_call_form(name):
    expr = parse(f"{name}(x > 1, y > 2)").final_expr
    assert isinstance(expr, Call) and expr.name == name and len(expr.args) == 2


def test_not_function_call_form_is_call():
    expr = parse("not(x > 1)").final_expr
    assert isinstance(expr, Call) and expr.name == "not"


def test_bang_stays_unary():
    assert isinstance(parse("!(x > 1)").final_expr, UnaryOp)


def test_infix_and_still_infix():
    expr = parse("x > 1 and y > 2").final_expr
    assert isinstance(expr, BinaryOp) and expr.op == "and"


def test_string_is_primary_in_kwarg():
    call = parse('ts_quantile(x, 20, driver="gaussian")').final_expr
    assert isinstance(call.kwargs["driver"], StringLiteral)


@pytest.mark.parametrize("src", ['"abc" + x', 'rank("x")'])
def test_string_outside_config_is_semantic_error(src):
    with pytest.raises(SemanticError, match="String literal"):
        analyze(parse(src), CATALOG)
