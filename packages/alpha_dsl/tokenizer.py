from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
from typing import Any

from .errors import SourceSpan, TokenizeError


class TokenType(Enum):
    NUMBER = auto()
    IDENT = auto()
    STRING = auto()
    PLUS = auto()
    MINUS = auto()
    STAR = auto()
    SLASH = auto()
    POWER = auto()
    LT = auto()
    GT = auto()
    LTE = auto()
    GTE = auto()
    EQEQ = auto()
    NEQ = auto()
    ASSIGN = auto()
    AND = auto()
    OR = auto()
    NOT = auto()
    QUESTION = auto()
    COLON = auto()
    LPAREN = auto()
    RPAREN = auto()
    COMMA = auto()
    SEMICOLON = auto()
    EOF = auto()


KEYWORDS = {
    "and": TokenType.AND,
    "or": TokenType.OR,
    "not": TokenType.NOT,
}


@dataclass(frozen=True)
class Token:
    type: TokenType
    value: Any
    span: SourceSpan


class Tokenizer:
    def __init__(self, source: str):
        self.source = source
        self.pos = 0
        self.line = 1
        self.column = 1

    def tokenize(self) -> list[Token]:
        tokens: list[Token] = []
        while True:
            self._skip_ignored()
            if self._at_end():
                tokens.append(Token(TokenType.EOF, None, SourceSpan(self.line, self.column)))
                return tokens

            line, column = self.line, self.column
            ch = self._current()

            if ch.isdigit():
                tokens.append(self._read_number(line, column))
                continue
            if ch.isalpha() or ch == "_":
                tokens.append(self._read_identifier(line, column))
                continue
            if ch == ".":
                raise TokenizeError("Numbers must start with a digit", SourceSpan(line, column))

            if ch in {'"', "'"}:
                tokens.append(self._read_string(line, column))
                continue

            two = ch + self._peek()
            if two in {"**", "<=", ">=", "==", "!=", "&&", "||"}:
                self._advance(); self._advance()
                ttype = {
                    "**": TokenType.POWER,
                    "<=": TokenType.LTE,
                    ">=": TokenType.GTE,
                    "==": TokenType.EQEQ,
                    "!=": TokenType.NEQ,
                    "&&": TokenType.AND,
                    "||": TokenType.OR,
                }[two]
                tokens.append(Token(ttype, two, SourceSpan(line, column)))
                continue

            single = {
                "+": TokenType.PLUS,
                "-": TokenType.MINUS,
                "*": TokenType.STAR,
                "/": TokenType.SLASH,
                "^": TokenType.POWER,
                "<": TokenType.LT,
                ">": TokenType.GT,
                "=": TokenType.ASSIGN,
                "!": TokenType.NOT,
                "?": TokenType.QUESTION,
                ":": TokenType.COLON,
                "(": TokenType.LPAREN,
                ")": TokenType.RPAREN,
                ",": TokenType.COMMA,
                ";": TokenType.SEMICOLON,
            }
            if ch in single:
                self._advance()
                tokens.append(Token(single[ch], ch, SourceSpan(line, column)))
                continue

            if ch in {"&", "|"}:
                raise TokenizeError(f"Use {'&&' if ch == '&' else '||'} for logical operators", SourceSpan(line, column))
            raise TokenizeError(f"Unexpected character {ch!r}", SourceSpan(line, column))

    def _read_number(self, line: int, column: int) -> Token:
        buf = []
        while self._current().isdigit():
            buf.append(self._advance())
        if self._current() == "." and self._peek().isdigit():
            buf.append(self._advance())
            while self._current().isdigit():
                buf.append(self._advance())
        if self._current() in {"e", "E"}:
            buf.append(self._advance())
            if self._current() in {"+", "-"}:
                buf.append(self._advance())
            if not self._current().isdigit():
                raise TokenizeError("Invalid scientific notation", SourceSpan(self.line, self.column))
            while self._current().isdigit():
                buf.append(self._advance())
        text = "".join(buf)
        value = float(text) if any(c in text for c in ".eE") else int(text)
        return Token(TokenType.NUMBER, value, SourceSpan(line, column))

    def _read_identifier(self, line: int, column: int) -> Token:
        buf = []
        while self._current().isalnum() or self._current() == "_":
            buf.append(self._advance())
        text = "".join(buf)
        return Token(KEYWORDS.get(text, TokenType.IDENT), text, SourceSpan(line, column))

    def _read_string(self, line: int, column: int) -> Token:
        quote = self._advance()
        buf = []
        while not self._at_end() and self._current() != quote:
            if self._current() == "\n":
                break
            buf.append(self._advance())
        if self._at_end() or self._current() != quote:
            raise TokenizeError("Unterminated string literal", SourceSpan(line, column))
        self._advance()
        return Token(TokenType.STRING, "".join(buf), SourceSpan(line, column))

    def _skip_ignored(self) -> None:
        while not self._at_end():
            ch = self._current()
            if ch in " \t\r\n":
                self._advance()
                continue
            if ch == "#":
                while not self._at_end() and self._current() != "\n":
                    self._advance()
                continue
            if ch == "/" and self._peek() == "*":
                start = SourceSpan(self.line, self.column)
                self._advance(); self._advance()
                while not self._at_end():
                    if self._current() == "*" and self._peek() == "/":
                        self._advance(); self._advance()
                        break
                    self._advance()
                else:
                    raise TokenizeError("Unterminated block comment", start)
                continue
            break

    def _at_end(self) -> bool:
        return self.pos >= len(self.source)

    def _current(self) -> str:
        return "\0" if self._at_end() else self.source[self.pos]

    def _peek(self) -> str:
        i = self.pos + 1
        return "\0" if i >= len(self.source) else self.source[i]

    def _advance(self) -> str:
        ch = self.source[self.pos]
        self.pos += 1
        if ch == "\n":
            self.line += 1
            self.column = 1
        else:
            self.column += 1
        return ch


def tokenize(source: str) -> list[Token]:
    return Tokenizer(source).tokenize()
