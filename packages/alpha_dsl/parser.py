from __future__ import annotations

from .ast import Assignment, BinaryOp, Call, Expr, Identifier, NumberLiteral, Program, StringLiteral, TernaryOp, UnaryOp
from .errors import ParseError
from .tokenizer import Token, TokenType, tokenize


class Parser:
    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.pos = 0

    def parse(self) -> Program:
        assignments: list[Assignment] = []
        final_expr: Expr | None = None

        while not self._check(TokenType.EOF):
            if self._check(TokenType.SEMICOLON):
                self._advance()
                continue
            if self._is_assignment_start():
                assignments.append(self._parse_assignment())
                continue
            final_expr = self._parse_expression()
            if self._check(TokenType.SEMICOLON):
                self._advance()
            if not self._check(TokenType.EOF):
                raise ParseError("Only assignments may appear before the final expression", self._current().span)
            break

        return Program(assignments=tuple(assignments), final_expr=final_expr)

    def _parse_assignment(self) -> Assignment:
        name = self._expect(TokenType.IDENT, "Expected assignment name")
        self._expect(TokenType.ASSIGN, "Expected '=' after assignment name")
        expr = self._parse_expression()
        self._expect(TokenType.SEMICOLON, "Assignment statements must end with ';'")
        return Assignment(name=name.value, expr=expr, span=name.span)

    def _parse_expression(self) -> Expr:
        return self._parse_ternary()

    def _parse_ternary(self) -> Expr:
        condition = self._parse_or()
        if self._match(TokenType.QUESTION):
            true_expr = self._parse_ternary()
            self._expect(TokenType.COLON, "Ternary operator requires ':'")
            false_expr = self._parse_ternary()
            return TernaryOp(condition=condition, true_expr=true_expr, false_expr=false_expr, span=condition.span)
        return condition

    def _parse_or(self) -> Expr:
        left = self._parse_and()
        while self._match(TokenType.OR):
            op = self._previous().value
            right = self._parse_and()
            left = BinaryOp(op=op, left=left, right=right, span=left.span)
        return left

    def _parse_and(self) -> Expr:
        left = self._parse_comparison()
        while self._match(TokenType.AND):
            op = self._previous().value
            right = self._parse_comparison()
            left = BinaryOp(op=op, left=left, right=right, span=left.span)
        return left

    def _parse_comparison(self) -> Expr:
        left = self._parse_additive()
        comparison_ops = (TokenType.LT, TokenType.GT, TokenType.LTE, TokenType.GTE, TokenType.EQEQ, TokenType.NEQ)
        while self._match(*comparison_ops):
            op = self._previous().value
            right = self._parse_additive()
            left = BinaryOp(op=op, left=left, right=right, span=left.span)
        return left

    def _parse_additive(self) -> Expr:
        left = self._parse_multiplicative()
        while self._match(TokenType.PLUS, TokenType.MINUS):
            op = self._previous().value
            right = self._parse_multiplicative()
            left = BinaryOp(op=op, left=left, right=right, span=left.span)
        return left

    def _parse_multiplicative(self) -> Expr:
        left = self._parse_power()
        while self._match(TokenType.STAR, TokenType.SLASH):
            op = self._previous().value
            right = self._parse_power()
            left = BinaryOp(op=op, left=left, right=right, span=left.span)
        return left

    def _parse_power(self) -> Expr:
        base = self._parse_unary()
        if self._match(TokenType.POWER):
            right = self._parse_power()
            return BinaryOp(op="**", left=base, right=right, span=base.span)
        return base

    def _parse_unary(self) -> Expr:
        if self._check(TokenType.NOT) and self._current().value == "not" \
                and self._peek_type() == TokenType.LPAREN:
            return self._parse_primary()
        if self._match(TokenType.MINUS, TokenType.NOT):
            tok = self._previous()
            op = "not" if tok.type == TokenType.NOT else tok.value
            return UnaryOp(op=op, operand=self._parse_unary(), span=tok.span)
        return self._parse_primary()

    def _parse_primary(self) -> Expr:
        if self._match(TokenType.NUMBER):
            tok = self._previous()
            return NumberLiteral(value=tok.value, span=tok.span)
        if self._match(TokenType.STRING):
            tok = self._previous()
            return StringLiteral(value=tok.value, span=tok.span)
        if self._check(TokenType.AND, TokenType.OR, TokenType.NOT) \
                and self._current().value in ("and", "or", "not") \
                and self._peek_type() == TokenType.LPAREN:
            tok = self._advance()
            self._advance()
            return self._finish_call(tok)
        if self._match(TokenType.IDENT):
            tok = self._previous()
            if self._match(TokenType.LPAREN):
                return self._finish_call(tok)
            return Identifier(name=tok.value, span=tok.span)
        if self._match(TokenType.LPAREN):
            expr = self._parse_expression()
            self._expect(TokenType.RPAREN, "Expected ')' after expression")
            return expr
        raise ParseError("Expected expression", self._current().span)

    def _finish_call(self, tok: Token) -> Call:
        args: list[Expr] = []
        kwargs: dict[str, Expr] = {}
        if not self._check(TokenType.RPAREN):
            self._parse_call_argument(args, kwargs)
            while self._match(TokenType.COMMA):
                self._parse_call_argument(args, kwargs)
        self._expect(TokenType.RPAREN, "Expected ')' after function arguments")
        return Call(name=tok.value, args=tuple(args), kwargs=kwargs, span=tok.span)

    def _parse_call_argument(self, args: list[Expr], kwargs: dict[str, Expr]) -> None:
        if self._check(TokenType.IDENT) and self._peek_type() == TokenType.ASSIGN:
            name_tok = self._advance()
            self._advance()
            value = self._parse_expression()
            if name_tok.value in kwargs:
                raise ParseError(f"Duplicate keyword argument '{name_tok.value}'", name_tok.span)
            kwargs[name_tok.value] = value
            return
        if kwargs:
            raise ParseError("Positional argument cannot follow a keyword argument", self._current().span)
        args.append(self._parse_expression())

    def _is_assignment_start(self) -> bool:
        return self._check(TokenType.IDENT) and self._peek_type() == TokenType.ASSIGN

    def _match(self, *types: TokenType) -> bool:
        if self._check(*types):
            self._advance()
            return True
        return False

    def _check(self, *types: TokenType) -> bool:
        return self._current().type in types

    def _expect(self, ttype: TokenType, message: str) -> Token:
        if not self._check(ttype):
            raise ParseError(message, self._current().span)
        return self._advance()

    def _advance(self) -> Token:
        tok = self.tokens[self.pos]
        if self.pos < len(self.tokens) - 1:
            self.pos += 1
        return tok

    def _current(self) -> Token:
        return self.tokens[self.pos]

    def _previous(self) -> Token:
        return self.tokens[self.pos - 1]

    def _peek_type(self) -> TokenType:
        if self.pos + 1 >= len(self.tokens):
            return TokenType.EOF
        return self.tokens[self.pos + 1].type


def parse(source: str) -> Program:
    return Parser(tokenize(source)).parse()
