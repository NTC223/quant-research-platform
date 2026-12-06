from __future__ import annotations

import math
import operator
from collections.abc import Collection
from typing import Any, Callable
import polars as pl

from .errors import EvaluationError, UnsupportedOperatorError
from .nan_handling import nan_handling_scope
from .polars_operators import POLARS_OPERATORS

BINARY_DISPATCH: dict[str, str] = {
    "+": "add", "-": "subtract", "*": "multiply", "/": "divide", "**": "power",
    "<": "less", "<=": "less_equal", ">": "greater", ">=": "greater_equal",
    "==": "equal", "!=": "not_equal", "and": "and", "or": "or",
}
UNARY_DISPATCH: dict[str, str] = {"-": "reverse", "not": "not"}
_TAKES_FILTER = frozenset({"add", "subtract", "multiply"})

_PY_BINARY: dict[str, Callable[[Any, Any], Any]] = {
    "+": operator.add, "-": operator.sub, "*": operator.mul, "/": operator.truediv,
    "**": operator.pow, "<": operator.lt, "<=": operator.le, ">": operator.gt,
    ">=": operator.ge, "==": operator.eq, "!=": operator.ne,
    "and": lambda a, b: a != 0 and b != 0, "or": lambda a, b: a != 0 or b != 0,
}
_PY_UNARY: dict[str, Callable[[Any], Any]] = {"-": operator.neg, "not": lambda a: a == 0}


def _fold(fn: Callable[..., Any], *values: Any) -> Any:
    if any(v is None for v in values):
        return None
    try:
        out = fn(*values)
    except (ZeroDivisionError, OverflowError, ValueError):
        return None
    if isinstance(out, bool):
        return 1.0 if out else 0.0
    if isinstance(out, complex) or (isinstance(out, float) and (math.isnan(out) or math.isinf(out))):
        return None
    return out


def _canonical(expr: pl.Expr) -> pl.Expr:
    f = expr.cast(pl.Float64)
    return pl.when(f.is_nan() | f.is_infinite()).then(None).otherwise(f)


def _is_numeric_node(node: dict[str, Any]) -> bool:
    return node.get("value_type") not in ("GROUP_FIELD", "CONFIG")


def _get_children(node: dict[str, Any], cache: dict[str, Any]) -> list[Any]:
    node_id = node.get("id")
    values: list[Any] = []
    for child_id in node.get("children", []):
        if child_id not in cache:
            raise EvaluationError(f"Child node '{child_id}' was not evaluated before parent '{node_id}'")
        values.append(cache[child_id])
    return values


def _all_constant(children: list[Any]) -> bool:
    return not any(isinstance(child, pl.Expr) for child in children)


def node_expr(node: dict[str, Any], cache: dict[str, Any]) -> Any:
    node_id = node.get("id")
    kind = node.get("kind")
    matrix = node.get("value_type") == "NUMERIC_MATRIX"
    if kind == "literal":
        if not matrix:
            return node.get("value")
        expr = _constant_column(_fold(lambda v: v, node.get("value")))
    elif kind == "field":
        ref = node.get("ref")
        if not isinstance(ref, str):
            raise EvaluationError(f"Field node '{node_id}' is missing ref")
        expr = pl.col(ref)
    elif kind == "call":
        ref = node.get("ref")
        if not isinstance(ref, str) or ref not in POLARS_OPERATORS:
            raise UnsupportedOperatorError(f"Unsupported operator '{ref}'")
        children = _get_children(node, cache)
        expr = POLARS_OPERATORS[ref](*children)
    elif kind in ("unary", "binary"):
        children = _get_children(node, cache)
        table, py_table, arity = (
            (UNARY_DISPATCH, _PY_UNARY, 1) if kind == "unary" else (BINARY_DISPATCH, _PY_BINARY, 2))
        if len(children) != arity:
            expected_str = "one child" if arity == 1 else "two children"
            raise EvaluationError(f"{kind.capitalize()} node '{node_id}' must have {expected_str}")
        ref = node.get("ref")
        if ref not in table:
            raise UnsupportedOperatorError(f"Unsupported {kind} operator '{ref}'")
        if _all_constant(children):
            folded = _fold(py_table[ref], *children)
            if not matrix:
                return folded
            expr = _constant_column(folded)
        else:
            op_name = table[ref]
            args = [*children, False] if op_name in _TAKES_FILTER else children
            expr = POLARS_OPERATORS[op_name](*args)
    elif kind == "ternary":
        children = _get_children(node, cache)
        if len(children) != 3:
            raise EvaluationError(f"Ternary node '{node_id}' must have three children")
        expr = POLARS_OPERATORS["if_else"](*children)
    else:
        raise EvaluationError(f"Unsupported DAG node kind '{kind}'")

    if _is_numeric_node(node):
        expr = _canonical(expr)
    return expr


def dag_parts(dag: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    nodes = dag.get("nodes")
    outputs = dag.get("outputs")
    if not isinstance(nodes, list) or not isinstance(outputs, dict):
        raise EvaluationError("DAG must contain list 'nodes' and dict 'outputs'")
    return nodes, outputs


def constant_outputs(lazy: pl.LazyFrame, outputs: dict[str, Any], cache: dict[str, Any]) -> pl.LazyFrame:
    for node_id in outputs.values():
        if node_id in cache and not isinstance(cache[node_id], pl.Expr):
            lazy = lazy.with_columns(_constant_column(_fold(lambda v: v, cache[node_id])).alias(node_id))
    return lazy


def evaluate_dag(dag: dict[str, Any], frame: pl.DataFrame, precomputed: Collection[str] = ()) -> pl.DataFrame:
    nodes, outputs = dag_parts(dag)

    lazy = frame.lazy()
    cache: dict[str, Any] = {}

    for node in nodes:
        node_id = node.get("id")
        if node_id in cache:
            continue
        if node_id in precomputed:
            cache[node_id] = pl.col(node_id)
            continue

        value = node_expr(node, cache)
        if not isinstance(value, pl.Expr):
            cache[node_id] = value
            continue
        lazy = lazy.with_columns(value.alias(node_id))
        cache[node_id] = pl.col(node_id)

    return constant_outputs(lazy, outputs, cache).collect()


def _constant_column(value: Any) -> pl.Expr:
    return pl.lit(None if value is None else float(value), dtype=pl.Float64)


def evaluate_artifact(
    artifact: dict[str, Any],
    frame: pl.DataFrame,
    *,
    nan_handling: str | None = None,
) -> pl.DataFrame:
    try:
        dag = artifact["dag"]
    except KeyError as exc:
        raise EvaluationError("Artifact is missing 'dag'") from exc
    basis = artifact.get("basis")
    if not isinstance(basis, dict):
        raise EvaluationError("artifact thiếu chú thích nền; biên dịch lại")
    _check_field_basis(dag, basis)
    from .asof_evaluator import evaluate_dag_asof

    if nan_handling is not None:
        with nan_handling_scope(nan_handling):
            return evaluate_dag_asof(dag, frame, basis)
    return evaluate_dag_asof(dag, frame, basis)


def _check_field_basis(dag: dict[str, Any], basis: dict[str, Any]) -> None:
    from .iceberg_reader import _basis_of

    nodes = dag.get("nodes") if isinstance(dag, dict) else None
    for node in nodes if isinstance(nodes, list) else ():
        if node.get("kind") != "field":
            continue
        ref = node.get("ref")
        hint = "biên dịch lại với catalog field YAML"
        try:
            p, q = _basis_of(ref)
        except (ValueError, TypeError) as exc:
            raise EvaluationError(f"Field '{ref}': catalog của engine không biết field này; {hint}") from exc
        expected = ("INV", 0, 0) if (p, q) == (0, 0) else ("HOM", p, q)
        entry = basis.get(node.get("id"))
        got = (entry.get("cls"), entry.get("p"), entry.get("q")) if isinstance(entry, dict) else None
        if got is None or got[0] != expected[0] or got[1] != expected[1] or got[2] != expected[2]:
            raise EvaluationError(
                f"Field '{ref}': artifact ghi nền {got}, catalog của engine ghi {expected}; {hint}")
