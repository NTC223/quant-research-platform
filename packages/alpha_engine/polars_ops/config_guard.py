from __future__ import annotations

from typing import Any
import polars as pl

from alpha_engine.errors import EvaluationError


def config_number(value: Any, op: str, arg: str) -> float:
    if (
        isinstance(value, bool)
        or value is None
        or isinstance(value, (str, pl.Expr))
        or not isinstance(value, (int, float))
    ):
        raise EvaluationError(
            f"Operator '{op}' argument '{arg}' must be a number, got {type(value).__name__} ({value!r})"
        )
    return float(value)


def config_int(value: Any, op: str, arg: str) -> int:
    if (
        isinstance(value, bool)
        or value is None
        or isinstance(value, (str, pl.Expr))
        or not isinstance(value, (int, float))
    ):
        raise EvaluationError(
            f"Operator '{op}' argument '{arg}' must be an integer, got {type(value).__name__} ({value!r})"
        )
    if isinstance(value, float) and not value.is_integer():
        raise EvaluationError(
            f"Operator '{op}' argument '{arg}' must be an integer, got float ({value!r})"
        )
    return int(value)
