from __future__ import annotations

from dataclasses import dataclass, field, replace

from . import ast
from .basis import LOOKBACK_EXTRA_ARGS, extra_lookback
from .errors import SemanticError
from .fields import FieldCatalog, FieldSpec, InMemoryFieldCatalog
from .registry import NO_DEFAULT, ArgSpec, OperatorRegistry, OperatorSpec, MIN_WINDOW_2
from .types import ValueType, common_numeric_type, compatible_types, is_numeric

RANK_FROM_END_ARGS: dict[str, tuple[str, ...]] = {
    "ts_backfill": ("k",),
    "kth_element": ("k",),
}


@dataclass(frozen=True)
class ResolvedExpr:
    expr: ast.Expr
    value_type: ValueType
    kind: str
    ref: str | None = None
    children: tuple[ResolvedExpr, ...] = ()
    literal_value: int | float | str | bool | None = None


@dataclass(frozen=True)
class ResolvedAssignment:
    name: str
    expr: ResolvedExpr


@dataclass(frozen=True)
class ResolvedProgram:
    assignments: tuple[ResolvedAssignment, ...]
    final_expr: ResolvedExpr | None
    fields: frozenset[str]
    lookback_days: int


@dataclass
class SemanticAnalyzer:
    field_catalog: FieldCatalog = field(default_factory=InMemoryFieldCatalog)
    operator_registry: OperatorRegistry = field(default_factory=OperatorRegistry)

    def analyze(self, program: ast.Program) -> ResolvedProgram:
        symbols: dict[str, ResolvedExpr] = {}
        assignments: list[ResolvedAssignment] = []
        fields: set[str] = set()
        lookback_days = 0

        for assignment in program.assignments:
            if self.field_catalog.resolve(assignment.name):
                raise SemanticError(f"Assignment '{assignment.name}' overwrites a field name", assignment.span)
            if assignment.name.lower() in symbols:
                raise SemanticError(f"Duplicate assignment '{assignment.name}'", assignment.span)
            resolved = self._resolve_expr(assignment.expr, symbols, fields)
            lookback_days = max(lookback_days, self._lookback(resolved))
            symbols[assignment.name.lower()] = resolved
            assignments.append(ResolvedAssignment(assignment.name, resolved))

        final_expr = None
        if program.final_expr:
            final_expr = self._resolve_expr(program.final_expr, symbols, fields)
            lookback_days = max(lookback_days, self._lookback(final_expr))

        return ResolvedProgram(tuple(assignments), final_expr, frozenset(fields), lookback_days)

    def _resolve_expr(self, expr: ast.Expr, symbols: dict[str, ResolvedExpr], fields: set[str]) -> ResolvedExpr:
        if isinstance(expr, ast.StringLiteral):
            raise SemanticError(
                "String literal is only allowed as an operator configuration argument "
                "(e.g. driver=\"gaussian\", ignore=\"NaN 0\")", expr.span)
        if isinstance(expr, ast.NumberLiteral):
            return ResolvedExpr(expr, ValueType.SCALAR, "literal", literal_value=expr.value)
        if isinstance(expr, ast.Identifier):
            if expr.name.lower() in symbols:
                bound = symbols[expr.name.lower()]
                return ResolvedExpr(expr, bound.value_type, "variable", ref=expr.name, children=(bound,))
            field_spec = self.field_catalog.resolve(expr.name)
            if field_spec:
                fields.add(expr.name)
                return ResolvedExpr(expr, field_spec.value_type, "field", ref=expr.name)
            if expr.name == "nan":
                return ResolvedExpr(expr, ValueType.NUMERIC_MATRIX, "literal", literal_value=None)
            raise SemanticError(f"Unresolved identifier '{expr.name}'", expr.span)
        if isinstance(expr, ast.Call):
            spec = self.operator_registry.resolve(expr.name)
            if not spec:
                raise SemanticError(f"Unknown operator '{expr.name}'", expr.span)
            children = self._bind_call_args(spec, expr, symbols, fields)
            return ResolvedExpr(expr, spec.returns, "call", ref=expr.name, children=children)
        if isinstance(expr, ast.UnaryOp):
            child = self._resolve_expr(expr.operand, symbols, fields)
            if expr.op == "-":
                if not is_numeric(child.value_type):
                    raise SemanticError("Unary '-' requires a numeric expression", expr.span)
                return ResolvedExpr(expr, child.value_type, "unary", ref="-", children=(child,))
            if expr.op == "not":
                if not is_numeric(child.value_type):
                    raise SemanticError("Logical not requires a numeric expression", expr.span)
                return ResolvedExpr(expr, child.value_type, "unary", ref="not", children=(child,))
            raise SemanticError(f"Unknown unary operator '{expr.op}'", expr.span)
        if isinstance(expr, ast.BinaryOp):
            left = self._resolve_expr(expr.left, symbols, fields)
            right = self._resolve_expr(expr.right, symbols, fields)
            return self._resolve_binary(expr, left, right)
        if isinstance(expr, ast.TernaryOp):
            condition = self._resolve_expr(expr.condition, symbols, fields)
            true_expr = self._resolve_expr(expr.true_expr, symbols, fields)
            false_expr = self._resolve_expr(expr.false_expr, symbols, fields)
            if not is_numeric(condition.value_type):
                raise SemanticError("Ternary condition must be numeric", expr.span)
            if not compatible_types(true_expr.value_type, false_expr.value_type):
                raise SemanticError("Ternary branches must have compatible types", expr.span)
            result_type = common_numeric_type(true_expr.value_type, false_expr.value_type) if is_numeric(true_expr.value_type) else true_expr.value_type
            return ResolvedExpr(expr, result_type, "ternary", children=(condition, true_expr, false_expr))
        raise SemanticError(f"Unsupported AST node {type(expr).__name__}", getattr(expr, "span", None))

    def _resolve_binary(self, expr: ast.BinaryOp, left: ResolvedExpr, right: ResolvedExpr) -> ResolvedExpr:
        op = expr.op
        if op in {"+", "-", "*", "/", "**"}:
            if not is_numeric(left.value_type) or not is_numeric(right.value_type):
                raise SemanticError(f"Operator '{op}' requires numeric operands", expr.span)
            return ResolvedExpr(expr, common_numeric_type(left.value_type, right.value_type), "binary", ref=op, children=(left, right))
        if op in {"<", ">", "<=", ">=", "==", "!="}:
            if not compatible_types(left.value_type, right.value_type):
                raise SemanticError(f"Comparison '{op}' requires compatible operands", expr.span)
            result_type = (
                common_numeric_type(left.value_type, right.value_type)
                if is_numeric(left.value_type) and is_numeric(right.value_type)
                else ValueType.NUMERIC_MATRIX
            )
            return ResolvedExpr(expr, result_type, "binary", ref=op, children=(left, right))
        if op in {"&&", "||", "and", "or"}:
            if not is_numeric(left.value_type) or not is_numeric(right.value_type):
                raise SemanticError(f"Operator '{op}' requires numeric operands", expr.span)
            ref = {"&&": "and", "||": "or"}.get(op, op)
            return ResolvedExpr(expr, common_numeric_type(left.value_type, right.value_type), "binary",
                                ref=ref, children=(left, right))
        raise SemanticError(f"Unknown binary operator '{op}'", expr.span)

    def _bind_call_args(self, spec: OperatorSpec, expr: ast.Call, symbols: dict[str, ResolvedExpr], fields: set[str]) -> tuple[ResolvedExpr, ...]:
        positional = [a for a in spec.args if a.name not in spec.keyword_only]
        keyword = [a for a in spec.args if a.name in spec.keyword_only]
        if len(expr.args) > len(positional) and not spec.variadic:
            raise SemanticError(
                f"Operator '{spec.name}' takes at most {len(positional)} positional arguments, "
                f"got {len(expr.args)}", expr.span)
        named = dict(expr.kwargs)
        pairs: list[tuple[ArgSpec, ast.Expr | None]] = []
        for idx, arg_spec in enumerate(positional):
            if idx < len(expr.args):
                if arg_spec.name in named:
                    raise SemanticError(f"Operator '{spec.name}' got multiple values for '{arg_spec.name}'", expr.span)
                pairs.append((arg_spec, expr.args[idx]))
            elif arg_spec.name in named:
                pairs.append((arg_spec, named.pop(arg_spec.name)))
            elif arg_spec.has_default:
                pairs.append((arg_spec, None))
            else:
                raise SemanticError(f"Operator '{spec.name}' missing required argument '{arg_spec.name}'", expr.span)
        if spec.variadic:
            pairs.extend((positional[-1], raw) for raw in expr.args[len(positional):])
        for arg_spec in keyword:
            if arg_spec.name in named:
                pairs.append((arg_spec, named.pop(arg_spec.name)))
            elif arg_spec.has_default:
                pairs.append((arg_spec, None))
            else:
                raise SemanticError(f"Operator '{spec.name}' missing required argument '{arg_spec.name}'", expr.span)
        if named:
            raise SemanticError(f"Operator '{spec.name}' got unexpected keyword argument(s) {sorted(named)}", expr.span)

        bound = [self._bind_one(spec, arg_spec, raw, expr, symbols, fields) for arg_spec, raw in pairs]
        self._check_types(spec, [p[0] for p in pairs], bound, expr)
        if spec.lookback_arg_index is not None:
            window = _unwrap_variable(bound[spec.lookback_arg_index])
            if window.kind != "literal" or window.literal_value is None:
                arg_name = pairs[spec.lookback_arg_index][0].name
                raise SemanticError(
                    f"Operator '{spec.name}' argument '{arg_name}' must be a literal number "
                    f"(look-back window), got a computed expression", expr.span)
            lookback_val = window.literal_value
            for extra_name in LOOKBACK_EXTRA_ARGS.get(spec.name, ()):
                for (a, _), b in zip(pairs, bound):
                    if a.name == extra_name and (isinstance(b.literal_value, bool)
                                                 or not isinstance(b.literal_value, (int, float))):
                        raise SemanticError(
                            f"Operator '{spec.name}' argument '{extra_name}' must be a literal number "
                            f"(look-back parameter), got '{b.literal_value}'", expr.span)
            arg_name = pairs[spec.lookback_arg_index][0].name
            if (isinstance(lookback_val, bool)
                    or not isinstance(lookback_val, (int, float))
                    or (isinstance(lookback_val, float) and not lookback_val.is_integer())
                    or lookback_val < 1):
                raise SemanticError(
                    f"Operator '{spec.name}' argument '{arg_name}': "
                    f"got invalid value '{lookback_val}', should be a positive integer", expr.span)
            if spec.name in MIN_WINDOW_2 and lookback_val < 2:
                raise SemanticError(
                    f"Operator '{spec.name}' argument '{arg_name}': "
                    f"got invalid value '{lookback_val}', window must be >= 2", expr.span)
            extras = [b.literal_value for (a, _), b in zip(pairs, bound)
                      if a.name in LOOKBACK_EXTRA_ARGS.get(spec.name, ())]
            if any(isinstance(v, (int, float)) and v < 0 for v in extras):
                raise SemanticError(
                    f"Operator '{spec.name}': look-back parameter must be >= 0 (negative looks ahead)", expr.span)
            for (a, _), b in zip(pairs, bound):
                if a.name in RANK_FROM_END_ARGS.get(spec.name, ()):
                    k = _unwrap_variable(b).literal_value
                    if (isinstance(k, bool) or not isinstance(k, (int, float))
                            or (isinstance(k, float) and not k.is_integer()) or k < 1):
                        raise SemanticError(
                            f"Operator '{spec.name}' argument '{a.name}': got invalid value '{k}', "
                            f"should be a positive integer (k < 1 looks ahead)", expr.span)
        bound = [
            replace(b, value_type=ValueType.NUMERIC_MATRIX)
            if a.value_type == ValueType.NUMERIC_MATRIX and b.value_type == ValueType.SCALAR else b
            for (a, _), b in zip(pairs, bound)
        ]
        if spec.check is not None:
            config = {a.name: b.literal_value for (a, _), b in zip(pairs, bound) if a.value_type == ValueType.CONFIG}
            message = spec.check(config)
            if message:
                raise SemanticError(f"Operator '{spec.name}': {message}", expr.span)
        return tuple(bound)

    def _bind_one(self, spec: OperatorSpec, arg_spec: ArgSpec, raw: ast.Expr | None, expr: ast.Call, symbols: dict[str, ResolvedExpr], fields: set[str]) -> ResolvedExpr:
        if raw is None:
            return self._config_literal(arg_spec.default, expr.span)
        if arg_spec.value_type == ValueType.CONFIG:
            return self._bind_config_arg(spec, arg_spec, raw, expr)
        if isinstance(raw, ast.StringLiteral) and arg_spec.value_type == ValueType.SCALAR:
            try:
                number = float(raw.value)
            except ValueError:
                raise SemanticError(
                    f"String literal '{raw.value}' is not a number (argument '{arg_spec.name}' "
                    f"of '{spec.name}')", expr.span) from None
            value = int(number) if number.is_integer() else number
            return ResolvedExpr(ast.NumberLiteral(value, raw.span), ValueType.SCALAR, "literal", literal_value=value)
        return self._resolve_expr(raw, symbols, fields)

    def _bind_config_arg(self, spec: OperatorSpec, arg_spec: ArgSpec, raw: ast.Expr, expr: ast.Call) -> ResolvedExpr:
        if isinstance(raw, ast.NumberLiteral):
            value: object = raw.value
        elif isinstance(raw, ast.UnaryOp) and raw.op == "-" and isinstance(raw.operand, ast.NumberLiteral):
            value = -raw.operand.value
        elif isinstance(raw, ast.StringLiteral):
            value = _coerce_config(raw.value)
        elif isinstance(raw, ast.Identifier):
            value = _coerce_config(raw.name)
        else:
            raise SemanticError(
                f"Operator '{spec.name}' argument '{arg_spec.name}' must be a literal "
                f"(number, string, true/false), got {type(raw).__name__}", expr.span)
        if isinstance(arg_spec.default, bool) and not isinstance(value, bool):
            raise SemanticError(
                f"Operator '{spec.name}' argument '{arg_spec.name}' must be one of [False, True], got '{value}'",
                expr.span)
        if arg_spec.allowed_values is not None and not isinstance(arg_spec.default, bool) \
                and value not in arg_spec.allowed_values:
            allowed = ", ".join(sorted(str(v) for v in arg_spec.allowed_values))
            raise SemanticError(
                f"Operator '{spec.name}' argument '{arg_spec.name}' must be one of [{allowed}], got '{value}'",
                expr.span)
        if arg_spec.parse is not None:
            try:
                value = arg_spec.parse(value)
            except ValueError as exc:
                raise SemanticError(f"Operator '{spec.name}' argument '{arg_spec.name}': {exc}", expr.span) from None
        return self._config_literal(value, expr.span)

    def _config_literal(self, value: object, span) -> ResolvedExpr:
        return ResolvedExpr(ast.NumberLiteral(0, span), ValueType.CONFIG, "literal", literal_value=value)

    def _check_types(self, spec: OperatorSpec, arg_specs: list[ArgSpec], bound: list[ResolvedExpr], expr: ast.Call) -> None:
        for idx, (arg_spec, child) in enumerate(zip(arg_specs, bound), start=1):
            expected = arg_spec.value_type
            if expected == ValueType.CONFIG or child.value_type == expected:
                continue
            if expected == ValueType.NUMERIC_MATRIX and child.value_type == ValueType.SCALAR:
                continue
            raise SemanticError(
                f"Operator '{spec.name}' argument {idx} expects {expected.value}, got {child.value_type.value}",
                expr.span)

    def _lookback(self, resolved: ResolvedExpr) -> int:
        own = 0
        if resolved.kind == "call" and resolved.ref:
            spec = self.operator_registry.resolve(resolved.ref)
            if spec and spec.lookback_arg_index is not None:
                arg = _unwrap_variable(resolved.children[spec.lookback_arg_index])
                if arg.literal_value is not None:
                    own = int(arg.literal_value)
            if spec:
                own += extra_lookback(spec, [child.literal_value for child in resolved.children])
        return own + max((self._lookback(child) for child in resolved.children), default=0)


def _unwrap_variable(resolved: ResolvedExpr) -> ResolvedExpr:
    while resolved.kind == "variable" and resolved.children:
        resolved = resolved.children[0]
    return resolved


def _coerce_config(name: str) -> object:
    if name in ("true", "True"):
        return True
    if name in ("false", "False"):
        return False
    return name


def analyze(program: ast.Program, field_catalog: FieldCatalog | None = None, operator_registry: OperatorRegistry | None = None) -> ResolvedProgram:
    return SemanticAnalyzer(field_catalog or InMemoryFieldCatalog(), operator_registry or OperatorRegistry()).analyze(program)
