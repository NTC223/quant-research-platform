import pytest

from alpha_dsl import TokenType, TokenizeError, tokenize


def token_pairs(source):
    return [(token.type, token.value) for token in tokenize(source)]


def test_tokenizes_worldquant_style_expression_with_comments():
    source = """
    # line comment
    /* block
       comment */
    alpha = -group_rank(fnd2_ebitdm, industry) - group_rank(fnd2_ebitfr, industry);
    group_rank(fn_assets_fair_val_a, industry) > 0.5 ? alpha * 2 : alpha
    """

    pairs = token_pairs(source)

    assert (TokenType.IDENT, "alpha") in pairs
    assert (TokenType.ASSIGN, "=") in pairs
    assert (TokenType.IDENT, "group_rank") in pairs
    assert (TokenType.QUESTION, "?") in pairs
    assert (TokenType.COLON, ":") in pairs
    assert pairs[-1] == (TokenType.EOF, None)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("a and b", [(TokenType.IDENT, "a"), (TokenType.AND, "and"), (TokenType.IDENT, "b")]),
        ("a or b", [(TokenType.IDENT, "a"), (TokenType.OR, "or"), (TokenType.IDENT, "b")]),
        ("not a", [(TokenType.NOT, "not"), (TokenType.IDENT, "a")]),
        ("a && b", [(TokenType.IDENT, "a"), (TokenType.AND, "&&"), (TokenType.IDENT, "b")]),
        ("a || b", [(TokenType.IDENT, "a"), (TokenType.OR, "||"), (TokenType.IDENT, "b")]),
        ("!a", [(TokenType.NOT, "!"), (TokenType.IDENT, "a")]),
    ],
)
def test_tokenizes_logical_symbolic_and_keyword_forms(source, expected):
    assert token_pairs(source)[:-1] == expected


def test_tokenizes_identifier_starting_with_underscore_and_scientific_number():
    pairs = token_pairs("_tmp = 1.5e-4;")

    assert pairs[:-1] == [
        (TokenType.IDENT, "_tmp"),
        (TokenType.ASSIGN, "="),
        (TokenType.NUMBER, 1.5e-4),
        (TokenType.SEMICOLON, ";"),
    ]


@pytest.mark.parametrize("source", ["/* missing end", "a & b", "a | b", ".5"])
def test_tokenizer_rejects_invalid_input(source):
    with pytest.raises(TokenizeError):
        tokenize(source)
