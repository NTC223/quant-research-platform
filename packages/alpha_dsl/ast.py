from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .errors import SourceSpan


class ASTNode:
    span: SourceSpan | None

    def to_dict(self) -> dict[str, Any]:
        raise NotImplementedError


@dataclass(frozen=True)
class Program(ASTNode):
    assignments: tuple[Assignment, ...]
    final_expr: Expr | None
    span: SourceSpan | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": "Program",
            "assignments": [a.to_dict() for a in self.assignments],
            "final_expr": self.final_expr.to_dict() if self.final_expr else None,
        }


@dataclass(frozen=True)
class Assignment(ASTNode):
    name: str
    expr: Expr
    span: SourceSpan | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"type": "Assignment", "name": self.name, "expr": self.expr.to_dict()}


class Expr(ASTNode):
    pass


@dataclass(frozen=True)
class NumberLiteral(Expr):
    value: int | float
    span: SourceSpan | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"type": "NumberLiteral", "value": self.value}


@dataclass(frozen=True)
class StringLiteral(Expr):
    value: str
    span: SourceSpan | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"type": "StringLiteral", "value": self.value}


@dataclass(frozen=True)
class Identifier(Expr):
    name: str
    span: SourceSpan | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"type": "Identifier", "name": self.name}


@dataclass(frozen=True)
class Call(Expr):
    name: str
    args: tuple[Expr, ...] = field(default_factory=tuple)
    kwargs: dict[str, Expr] = field(default_factory=dict)
    span: SourceSpan | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": "Call",
            "name": self.name,
            "args": [a.to_dict() for a in self.args],
            "kwargs": {k: v.to_dict() for k, v in self.kwargs.items()},
        }


@dataclass(frozen=True)
class UnaryOp(Expr):
    op: str
    operand: Expr
    span: SourceSpan | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"type": "UnaryOp", "op": self.op, "operand": self.operand.to_dict()}


@dataclass(frozen=True)
class BinaryOp(Expr):
    op: str
    left: Expr
    right: Expr
    span: SourceSpan | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"type": "BinaryOp", "op": self.op, "left": self.left.to_dict(), "right": self.right.to_dict()}


@dataclass(frozen=True)
class TernaryOp(Expr):
    condition: Expr
    true_expr: Expr
    false_expr: Expr
    span: SourceSpan | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": "TernaryOp",
            "condition": self.condition.to_dict(),
            "true_expr": self.true_expr.to_dict(),
            "false_expr": self.false_expr.to_dict(),
        }
