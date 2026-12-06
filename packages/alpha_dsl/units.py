from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .types import ValueType

if TYPE_CHECKING:
    from .fields import FieldCatalog
    from .semantic import ResolvedExpr, ResolvedProgram


DIMENSIONS = ("CSPrice", "CSShare", "TSPrice", "TSShare")
_TO_TS = {"CSPrice": "TSPrice", "CSShare": "TSShare", "TSPrice": "TSPrice", "TSShare": "TSShare"}
_BASE = {"CSPrice": "Price", "TSPrice": "Price", "CSShare": "Share", "TSShare": "Share"}


@dataclass(frozen=True)
class Unit:
    exponents: tuple[tuple[str, int], ...] = ()

    @classmethod
    def of(cls, mapping: dict[str, int]) -> Unit:
        for dim in mapping:
            if dim not in _BASE:
                raise ValueError(f"unknown unit dimension '{dim}', want one of {', '.join(DIMENSIONS)}")
        return cls(tuple(sorted((d, e) for d, e in mapping.items() if e != 0)))

    @classmethod
    def parse(cls, text: str | None) -> Unit:
        if text is None or not str(text).strip():
            return DIMENSIONLESS
        mapping: dict[str, int] = {}
        for part in str(text).split(","):
            dim, sep, exp = part.strip().partition(":")
            dim = dim.strip()
            if not sep:
                raise ValueError(f"bad unit term '{part.strip()}', want 'Dimension:exponent'")
            if dim in mapping:
                raise ValueError(f"duplicate unit dimension '{dim}'")
            try:
                mapping[dim] = int(exp.strip())
            except ValueError:
                raise ValueError(f"unit exponent must be an integer, got '{exp.strip()}'") from None
        return cls.of(mapping)

    def mul(self, other: Unit) -> Unit:
        out = dict(self.exponents)
        for dim, exp in other.exponents:
            out[dim] = out.get(dim, 0) + exp
        return Unit.of(out)

    def inv(self) -> Unit:
        return Unit.of({dim: -exp for dim, exp in self.exponents})

    def div(self, other: Unit) -> Unit:
        return self.mul(other.inv())

    def to_ts(self) -> Unit:
        out: dict[str, int] = {}
        for dim, exp in self.exponents:
            out[_TO_TS[dim]] = out.get(_TO_TS[dim], 0) + exp
        return Unit.of(out)

    def _collapsed(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for dim, exp in self.exponents:
            out[_BASE[dim]] = out.get(_BASE[dim], 0) + exp
        return {base: exp for base, exp in out.items() if exp != 0}

    def compatible(self, other: Unit) -> bool:
        return self._collapsed() == other._collapsed()

    def render(self) -> str:
        return "Unit[" + ",".join(f"{dim}:{exp}" for dim, exp in self.exponents) + "]"


DIMENSIONLESS = Unit()


SAME = "SAME"
COMPARE = "COMPARE"
BRANCH = "BRANCH"
TRADE_WHEN = "TRADE_WHEN"
MUL = "MUL"
DIV = "DIV"
INV = "INV"
DROP = "DROP"
KEEP = "KEEP"
TS = "TS"
TS_PRODUCT = "TS_PRODUCT"
UNITLESS = "UNITLESS"
REGRESSION = "REGRESSION"
GROUP_OUT = "GROUP_OUT"

RULES: dict[str, str] = {
    "add": SAME,
    "subtract": SAME,
    "max": SAME,
    "min": SAME,
    "less": COMPARE,
    "less_equal": COMPARE,
    "greater": COMPARE,
    "greater_equal": COMPARE,
    "equal": COMPARE,
    "not_equal": COMPARE,
    "if_else": BRANCH,
    "trade_when": TRADE_WHEN,
    "multiply": MUL,
    "divide": DIV,
    "inverse": INV,
    "rank": DROP,
    "zscore": DROP,
    "scale": DROP,
    "normalize": DROP,
    "sign": DROP,
    "ts_rank": DROP,
    "ts_corr": DROP,
    "ts_zscore": DROP,
    "group_rank": DROP,
    "quantile": DROP,
    "group_zscore": DROP,
    "group_scale": DROP,
    "ts_scale": DROP,
    "ts_quantile": DROP,
    "ts_arg_max": DROP,
    "ts_arg_min": DROP,
    "ts_count_nans": DROP,
    "days_from_last_change": DROP,
    "is_nan": DROP,
    "and": DROP,
    "or": DROP,
    "not": DROP,
    "ts_step": DROP,
    "abs": KEEP,
    "winsorize": KEEP,
    "signed_power": KEEP,
    "group_neutralize": KEEP,
    "reverse": KEEP,
    "group_mean": KEEP,
    "group_backfill": KEEP,
    "pasteurize": KEEP,
    "ts_mean": TS,
    "ts_delta": TS,
    "ts_std_dev": TS,
    "ts_sum": TS,
    "ts_decay_linear": TS,
    "ts_delay": TS,
    "ts_backfill": TS,
    "kth_element": TS,
    "ts_av_diff": TS,
    "last_diff_value": TS,
    "ts_covariance": TS_PRODUCT,
    "power": UNITLESS,
    "log": UNITLESS,
    "sqrt": UNITLESS,
    "ts_product": UNITLESS,
    "hump": UNITLESS,
    "ts_regression": REGRESSION,
    "bucket": GROUP_OUT,
    "densify": GROUP_OUT,
}

_FOLDED = frozenset({"add", "subtract"})

_BINARY_OP = {
    "+": "add", "-": "subtract", "*": "multiply", "/": "divide", "**": "power",
    "<": "less", "<=": "less_equal", ">": "greater", ">=": "greater_equal",
    "==": "equal", "!=": "not_equal", "and": "and", "or": "or",
}


def check_units(program: ResolvedProgram, catalog: FieldCatalog) -> list[dict]:
    return _Checker(catalog).run(program)


def _is_nan(node: ResolvedExpr) -> bool:
    if node.kind == "literal" and node.literal_value is None and node.value_type != ValueType.CONFIG:
        return True
    if node.kind == "variable" and node.children:
        return _is_nan(node.children[0])
    return False


class _Checker:
    def __init__(self, catalog: FieldCatalog):
        self._catalog = catalog
        self._vars: dict[str, Unit | None] = {}
        self._warnings: list[dict] = []

    def run(self, program: ResolvedProgram) -> list[dict]:
        for assignment in program.assignments:
            self._vars[assignment.name.lower()] = self._unit(assignment.expr)
        if program.final_expr is not None:
            self._unit(program.final_expr)
        return self._warnings

    def _unit(self, node: ResolvedExpr) -> Unit | None:
        if node.kind == "variable":
            return self._vars[node.ref.lower()]
        if node.kind == "literal":
            if node.value_type == ValueType.CONFIG:
                return None
            return DIMENSIONLESS
        if node.kind == "field":
            spec = self._catalog.resolve(node.ref)
            if spec.value_type == ValueType.GROUP_FIELD:
                return None
            return Unit.parse(spec.dsl_unit)
        units = [self._unit(child) for child in node.children]
        if node.kind == "unary":
            return units[0] if node.ref == "-" else self._apply("not", node, units)
        if node.kind == "binary":
            return self._apply(_BINARY_OP[node.ref], node, units)
        if node.kind == "ternary":
            return self._apply("if_else", node, units)
        if node.kind == "call":
            return self._apply(node.ref, node, units)
        raise ValueError(f"check_units: unsupported node kind '{node.kind}'")

    def _apply(self, op: str, node: ResolvedExpr, units: list[Unit | None]) -> Unit | None:
        rule, kids = RULES[op], node.children
        if rule == GROUP_OUT:
            return None
        if rule == DROP:
            return DIMENSIONLESS
        if rule == KEEP:
            return units[0]
        if rule == TS:
            return units[0].to_ts()
        if rule == INV:
            return units[0].inv()
        if rule == DIV:
            return units[0].div(units[1])
        if rule == MUL:
            out = DIMENSIONLESS
            for u in units:
                if u is not None:
                    out = out.mul(u)
            return out
        if rule == TS_PRODUCT:
            return units[0].mul(units[1]).to_ts()
        if rule == TRADE_WHEN:
            return units[1]
        if rule == UNITLESS:
            for i, (u, kid) in enumerate(zip(units, kids)):
                if u is not None and not u.compatible(DIMENSIONLESS):
                    self._warn(op, i, DIMENSIONLESS, u, kid)
            return DIMENSIONLESS
        if rule == BRANCH:
            if units[2].compatible(units[1]):
                return units[1]
            if _is_nan(kids[1]):
                self._warn(op, 1, units[2], units[1], kids[1])
                return units[2]
            self._warn(op, 2, units[1], units[2], kids[2])
            return DIMENSIONLESS if not _is_nan(kids[2]) else units[1]
        if rule == REGRESSION:
            expected = units[0].to_ts()
            if not units[1].compatible(expected):
                self._warn(op, 1, expected, units[1], kids[1])
                return DIMENSIONLESS
            return expected if kids[4].literal_value == 0 else DIMENSIONLESS
        if rule in (SAME, COMPARE):
            inputs = [(kid, u) for kid, u in zip(kids, units) if u is not None]
            result = self._same(op, inputs)
            return DIMENSIONLESS if rule == COMPARE else result
        raise ValueError(f"check_units: unknown rule '{rule}' for '{op}'")

    def _same(self, op: str, inputs: list[tuple[ResolvedExpr, Unit]]) -> Unit:
        active = [(i, kid, u) for i, (kid, u) in enumerate(inputs) if not _is_nan(kid)]
        if not active:
            return DIMENSIONLESS
        if op in _FOLDED:
            acc = active[0][2]
            for _, kid, u in active[1:]:
                if not u.compatible(acc):
                    self._warn(op, 1, acc, u, kid)
                    acc = DIMENSIONLESS
            return acc
        first = active[0][2]
        mismatch = False
        for index, kid, u in active[1:]:
            if not u.compatible(first):
                self._warn(op, index, first, u, kid)
                mismatch = True
        return DIMENSIONLESS if mismatch else first


    def _warn(self, op: str, index: int, expected: Unit, found: Unit, kid: ResolvedExpr) -> None:
        if _is_nan(kid):
            return
        exp, fnd = expected.render(), found.render()
        span = kid.expr.span
        self._warnings.append({
            "code": "UNIT_MISMATCH",
            "severity": "warning",
            "op": op,
            "index": index,
            "expected": exp,
            "found": fnd,
            "message": f'Incompatible unit for input of "{op}" at index {index}, expected "{exp}", found "{fnd}"',
            "span": span.to_dict() if span else None,
        })
