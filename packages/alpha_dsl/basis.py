from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from .registry import REALISED_ON_GEN, OperatorSpec, resolved_basis_rule

BINARY_OPERATOR_NAMES: dict[str, str] = {
    "+": "add", "-": "subtract", "*": "multiply", "/": "divide", "**": "power",
    "<": "less", "<=": "less_equal", ">": "greater", ">=": "greater_equal",
    "==": "equal", "!=": "not_equal", "and": "and", "or": "or",
}
UNARY_OPERATOR_NAMES: dict[str, str] = {"-": "reverse", "not": "not"}

_MATRIX_TYPES = frozenset({"NUMERIC_MATRIX", "GROUP_FIELD"})

LOOKBACK_EXTRA_ARGS: dict[str, tuple[str, ...]] = {
    "ts_regression": ("lag",),
}


def _extra_lookback(spec: OperatorSpec, literal_values: Sequence[Any]) -> tuple[int, bool]:
    names = LOOKBACK_EXTRA_ARGS.get(spec.name, ())
    if not names or spec.variadic:
        return 0, True
    order = [a.name for a in spec.args if a.name not in spec.keyword_only] \
        + [a.name for a in spec.args if a.name in spec.keyword_only]
    extra, readable = 0, True
    for name in names:
        idx = order.index(name)
        value = literal_values[idx] if idx < len(literal_values) else None
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if value > 0:
                extra += math.ceil(value)
        elif idx < len(literal_values):
            readable = False
    return extra, readable


def extra_lookback(spec: OperatorSpec, literal_values: Sequence[Any]) -> int:
    return _extra_lookback(spec, literal_values)[0]


_Cls = tuple[bool, float, float]
_GEN: _Cls = (True, 0, 0)
_INV: _Cls = (False, 0, 0)


def _hom(p: float, q: float) -> _Cls:
    return (False, p, q)


def _same_degree(operands: list[_Cls]) -> bool:
    return all(not c[0] for c in operands) and len({(c[1], c[2]) for c in operands}) <= 1


def _all_inv(operands: list[_Cls]) -> bool:
    return all(not c[0] and c[1] == 0 and c[2] == 0 for c in operands)


def _no_gen(operands: list[_Cls]) -> bool:
    return all(not c[0] for c in operands)


def _num(x: float) -> float:
    return int(x) if float(x).is_integer() else x


def _regression_class(y: _Cls, x: _Cls, rettype: int | None) -> _Cls:
    if rettype is None or rettype not in range(10):
        return _GEN
    if y[0] or x[0]:
        return _GEN
    py, qy = y[1], y[2]
    px, qx = x[1], x[2]
    if rettype in (0, 1, 3, 9):
        return _hom(py, qy)
    if rettype in (2, 8):
        return _hom(py - px, qy - qx)
    if rettype in (4, 5, 7):
        return _hom(2 * py, 2 * qy)
    if rettype == 6:
        return _INV
    return _GEN


def _rule_class(rule: str, operands: list[_Cls], *, const_exp: float | None, is_sqrt: bool,
                filter_on: bool = False, rettype: int | None = None) -> _Cls:
    if rule == "stateful" or rule == "ts_none":
        return _INV
    if not operands:
        return _INV
    if rule == "same":
        return _hom(operands[0][1], operands[0][2]) if _same_degree(operands) else _GEN
    if rule in ("mul", "div"):
        if not _no_gen(operands):
            return _GEN
        if rule == "mul" and filter_on:
            return _INV if _all_inv(operands) else _GEN
        sign = 1 if rule == "mul" else -1
        p, q = operands[0][1], operands[0][2]
        for c in operands[1:]:
            p, q = p + sign * c[1], q + sign * c[2]
        return _hom(p, q)
    if rule == "inv":
        return _GEN if operands[0][0] else _hom(-operands[0][1], -operands[0][2])
    if rule == "pow":
        base = operands[0]
        if is_sqrt:
            const_exp = 0.5
        if const_exp is not None:
            return _GEN if base[0] else _hom(base[1] * const_exp, base[2] * const_exp)
        if len(operands) >= 2 and _all_inv(operands[:2]):
            return _INV
        return _GEN
    if rule in ("keep", "ts_linear"):
        return operands[0]
    if rule in ("sign", "truth", "ts_invariant"):
        return _INV if _no_gen(operands) else _GEN
    if rule == "cmp":
        return _INV if _same_degree(operands) else _GEN
    if rule == "if_else":
        cond, branches = operands[0], operands[1:]
        if _all_inv([cond]) and branches and _same_degree(branches):
            return _hom(branches[0][1], branches[0][2])
        return _GEN
    if rule in ("absolute", "xs", "ts_expand"):
        return _INV if _all_inv(operands) else _GEN
    if rule == "ts_cov":
        if len(operands) == 2 and _no_gen(operands):
            return _hom(operands[0][1] + operands[1][1], operands[0][2] + operands[1][2])
        return _GEN
    if rule == "ts_regression":
        if len(operands) == 2:
            return _regression_class(operands[0], operands[1], rettype)
        return _GEN
    return _GEN


def classify_dag(
    dag: Mapping[str, Any],
    field_basis: Mapping[str, tuple[int, int]],
    specs: Mapping[str, OperatorSpec],
) -> dict[str, dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    classes: dict[str, _Cls] = {}
    out: dict[str, dict[str, Any]] = {}

    for node in dag["nodes"]:
        nid, kind = node["id"], node["kind"]
        children = [by_id[c] for c in node["children"]]
        by_id[nid] = node
        rule = kind
        const_exp: float | None = None
        own_lb = 0

        if kind == "literal":
            cls = _INV
        elif kind == "field":
            p, q = field_basis.get(node["ref"], (0, 0))
            cls = _INV if (p, q) == (0, 0) else _hom(p, q)
        else:
            spec: OperatorSpec | None = None
            if kind == "call":
                name = node["ref"]
            elif kind == "binary":
                name = BINARY_OPERATOR_NAMES.get(node["ref"])
            elif kind == "unary":
                name = UNARY_OPERATOR_NAMES.get(node["ref"])
            else:
                name = "if_else" if kind == "ternary" else None
            spec = specs.get(name) if name else None
            if spec is None:
                rule, cls = "unknown", _GEN
            else:
                rule = resolved_basis_rule(spec)
                rettype: int | None = None
                if kind == "call":
                    operand_nodes = [c for c in children if c["value_type"] in _MATRIX_TYPES]
                    idx = spec.lookback_arg_index
                    window_ok = True
                    if idx is not None and idx < len(children):
                        w = children[idx]
                        if w["kind"] == "literal" and w["value"] is not None:
                            own_lb = int(w["value"])
                        else:
                            window_ok = False
                    extra, extra_ok = _extra_lookback(
                        spec, [c["value"] if c["kind"] == "literal" else None for c in children])
                    own_lb = own_lb + extra if (window_ok and extra_ok) else 0
                    if rule == "ts_regression":
                        if len(children) > 4:
                            c4 = children[4]
                            if c4["kind"] == "literal" and isinstance(c4["value"], (int, float)) \
                                    and not isinstance(c4["value"], bool):
                                val = float(c4["value"])
                                if val.is_integer():
                                    rettype = int(val)
                        else:
                            rettype = 0
                else:
                    operand_nodes = children
                if rule == "pow" and len(operand_nodes) >= 2:
                    e = operand_nodes[1]
                    if e["kind"] == "literal" and isinstance(e["value"], (int, float)) \
                            and not isinstance(e["value"], bool):
                        const_exp = e["value"]
                op_cls = [classes[c["id"]] for c in operand_nodes]
                filter_on = any(c["kind"] == "literal" and c["value_type"] == "CONFIG" and c["value"] is True
                                for c in children)
                cls = _rule_class(rule, op_cls, const_exp=const_exp, is_sqrt=(name == "sqrt"),
                                  filter_on=filter_on, rettype=rettype)
                if name in REALISED_ON_GEN and any(c[0] for c in op_cls):
                    cls, rule = _INV, "stateful"

        classes[nid] = cls
        gen, p, q = cls
        if not gen and p == 0 and q == 0:
            label, p, q = "INV", 0, 0
        elif gen:
            label, p, q = "GEN", 0, 0
        else:
            label = "HOM"
        lb = own_lb + max((out[c["id"]]["lb"] for c in children), default=0)
        out[nid] = {"cls": label, "p": _num(p), "q": _num(q), "rule": rule, "lb": lb}
    return out
