from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any, Callable

from .types import ValueType

OPERATOR_REGISTRY_VERSION = "0.25.0"


class OperatorCategory(str, Enum):
    CROSS_SECTIONAL = "cross_sectional"
    TIME_SERIES = "time_series"
    GROUP = "group"
    MATH = "math"
    LOGICAL = "logical"
    TRANSFORMATIONAL = "transformational"
    INTERNAL = "internal"


class _NoDefault:
    def __repr__(self) -> str:
        return "NO_DEFAULT"


NO_DEFAULT: Any = _NoDefault()


@dataclass(frozen=True)
class ArgSpec:
    name: str
    value_type: ValueType
    default: Any = NO_DEFAULT
    allowed_values: frozenset[Any] | None = None
    parse: Callable[[Any], Any] | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        if self.allowed_values is None and isinstance(self.default, bool):
            object.__setattr__(self, "allowed_values", frozenset({True, False}))

    @property
    def has_default(self) -> bool:
        return self.default is not NO_DEFAULT


@dataclass(frozen=True)
class OperatorSpec:
    name: str
    args: tuple[ArgSpec, ...]
    returns: ValueType
    category: OperatorCategory
    deterministic: bool = True
    lookback_arg_index: int | None = None
    variadic: bool = False
    signature: str = ""
    description: str = ""
    keyword_only: tuple[str, ...] = ()
    check: Callable[[dict[str, Any]], str | None] | None = field(default=None, compare=False)
    basis: str | None = None

    @property
    def required_arity(self) -> int:
        return sum(1 for a in self.args if not a.has_default)

    @property
    def max_arity(self) -> int | None:
        return None if self.variadic else len(self.args)


class OperatorRegistry:
    def __init__(self, operators: dict[str, OperatorSpec] | None = None):
        self._operators = operators or default_operator_specs()

    def resolve(self, name: str) -> OperatorSpec | None:
        return self._operators.get(name)

    def names(self) -> set[str]:
        return set(self._operators)


def _numbers(value: Any, what: str) -> list[float]:
    try:
        return [float(p) for p in str(value).split(",") if p.strip() != ""]
    except ValueError:
        raise ValueError(f"{what} must be comma-separated numbers, got '{value}'") from None


def _parse_bucket_range(value: Any) -> str:
    parts = _numbers(value, "range")
    if len(parts) != 3:
        raise ValueError("range must be 'start, end, step'")
    start, end, step = parts
    if step <= 0:
        raise ValueError("range step must be > 0")
    if end <= start:
        raise ValueError("range end must be > start")
    return ",".join(repr(p) for p in parts)


def _parse_bucket_edges(value: Any) -> str:
    parts = _numbers(value, "buckets")
    if not parts:
        raise ValueError("buckets must list at least one boundary")
    if any(b <= a for a, b in zip(parts, parts[1:])):
        raise ValueError("buckets boundaries must be strictly increasing")
    return ",".join(repr(p) for p in parts)


def _check_bucket(config: dict[str, Any]) -> str | None:
    if (config.get("range") is None) == (config.get("buckets") is None):
        return "exactly one of range= or buckets= is required"
    return None


_DRIVERS = frozenset({"gaussian", "uniform", "cauchy"})


def _parse_rate(value: Any) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise ValueError(f"rate must be a number >= 0, got '{value}'")
    return value


def _parse_positive(value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError(f"must be a number > 0, got '{value}'")
    try:
        val = float(value)
    except (ValueError, TypeError):
        raise ValueError(f"must be a number > 0, got '{value}'") from None
    if not math.isfinite(val) or val <= 0:
        raise ValueError(f"must be a number > 0, got '{value}'")
    return val


def _parse_nonneg(value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError(f"must be a number >= 0, got '{value}'")
    try:
        val = float(value)
    except (ValueError, TypeError):
        raise ValueError(f"must be a number >= 0, got '{value}'") from None
    if not math.isfinite(val) or val < 0:
        raise ValueError(f"must be a number >= 0, got '{value}'")
    return val


def _parse_real(value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError(f"must be a number, got '{value}'")
    try:
        val = float(value)
    except (ValueError, TypeError):
        raise ValueError(f"must be a number, got '{value}'") from None
    if not math.isfinite(val):
        raise ValueError(f"must be a finite number, got '{value}'")
    return val


def _parse_int_range(lo: int, hi: int | None = None) -> Callable[[Any], int]:
    def _parser(value: Any) -> int:
        if isinstance(value, bool):
            raise ValueError(f"must be an integer, got '{value}'")
        try:
            num = float(value)
        except (ValueError, TypeError):
            raise ValueError(f"must be an integer, got '{value}'") from None
        if not math.isfinite(num) or not num.is_integer():
            if lo == 1 and hi is None:
                raise ValueError(f"should be a positive integer, got '{value}'")
            raise ValueError(f"must be an integer, got '{value}'")
        val = int(num)
        if val < lo or (hi is not None and val > hi):
            if lo == 1 and hi is None:
                raise ValueError(f"should be a positive integer, got '{value}'")
            if hi is not None:
                raise ValueError(f"must be an integer in [{lo}, {hi}], got '{value}'")
            raise ValueError(f"must be an integer >= {lo}, got '{value}'")
        return val

    return _parser


def _parse_ignore(value: Any) -> str:
    out = []
    for token in str(value).split():
        if token.lower() == "nan":
            out.append("NaN")
            continue
        try:
            out.append(repr(float(token)))
        except ValueError:
            raise ValueError(f"ignore tokens must be NaN or numbers, got '{token}'") from None
    return " ".join(out)


BASIS_RULES = frozenset({
    "same", "mul", "div", "inv", "pow", "keep", "sign", "truth", "cmp", "if_else", "absolute", "xs",
    "ts_linear", "ts_invariant", "ts_cov", "ts_expand", "ts_none", "stateful", "ts_regression",
})

_EXPLICIT_BASIS: dict[str, str] = {
    "add": "same", "subtract": "same", "max": "same", "min": "same",
    "multiply": "mul", "divide": "div", "inverse": "inv",
    "power": "pow", "signed_power": "pow", "sqrt": "pow",
    "abs": "keep", "reverse": "keep", "pasteurize": "keep",
    "sign": "sign", "and": "truth", "or": "truth", "not": "truth", "is_nan": "truth",
    "less": "cmp", "less_equal": "cmp", "greater": "cmp", "greater_equal": "cmp",
    "equal": "cmp", "not_equal": "cmp", "if_else": "if_else",
    "ts_delay": "ts_linear", "ts_delta": "ts_linear", "ts_mean": "ts_linear", "ts_sum": "ts_linear",
    "ts_decay_linear": "ts_linear", "ts_std_dev": "ts_linear", "ts_av_diff": "ts_linear",
    "ts_backfill": "ts_linear", "last_diff_value": "ts_linear",
    "ts_rank": "ts_invariant", "ts_zscore": "ts_invariant", "ts_scale": "ts_invariant",
    "ts_quantile": "ts_invariant", "ts_arg_max": "ts_invariant", "ts_arg_min": "ts_invariant",
    "ts_corr": "ts_invariant", "ts_count_nans": "ts_invariant", "days_from_last_change": "ts_invariant",
    "ts_covariance": "ts_cov", "ts_step": "ts_none", "ts_regression": "ts_regression",
    "trade_when": "stateful", "hump": "stateful",
    "group_backfill": "ts_expand",
}

REALISED_ON_GEN = frozenset({"days_from_last_change", "ts_backfill"})

MIN_WINDOW_2: frozenset[str] = frozenset({
    "ts_std_dev", "ts_zscore", "ts_corr", "ts_covariance",
    "ts_quantile", "ts_scale", "ts_regression",
})


def resolved_basis_rule(spec: "OperatorSpec") -> str:
    if spec.basis is not None:
        return spec.basis
    if spec.category is OperatorCategory.TIME_SERIES:
        return "ts_expand"
    if spec.category in (OperatorCategory.CROSS_SECTIONAL, OperatorCategory.GROUP):
        return "xs"
    return "absolute"


def default_operator_specs() -> dict[str, OperatorSpec]:
    vt = ValueType
    cs = OperatorCategory.CROSS_SECTIONAL
    ts = OperatorCategory.TIME_SERIES
    grp = OperatorCategory.GROUP
    math = OperatorCategory.MATH
    logical = OperatorCategory.LOGICAL

    def a(name: str, value_type: ValueType, default: Any = NO_DEFAULT, *,
          allowed: frozenset[Any] | None = None, parse: Callable[[Any], Any] | None = None) -> ArgSpec:
        return ArgSpec(name, value_type, default, allowed, parse)

    specs: dict[str, OperatorSpec] = {
        "rank": OperatorSpec("rank", (a("x", vt.NUMERIC_MATRIX), a("rate", vt.CONFIG, 2, parse=_parse_rate)), vt.NUMERIC_MATRIX, cs,
            signature="rank(x, rate=2)", description="Cross-sectional rank per day mapped to [0, 1]: (position-1)/(n-1), ties averaged. rate only controls sort precision on BRAIN; this engine always sorts exactly."),
        "zscore": OperatorSpec("zscore", (a("x", vt.NUMERIC_MATRIX),), vt.NUMERIC_MATRIX, cs,
            signature="zscore(x)", description="Cross-sectional z-score standardization per day."),
        "scale": OperatorSpec("scale", (a("x", vt.NUMERIC_MATRIX), a("scale", vt.CONFIG, 1, parse=_parse_positive), a("longscale", vt.CONFIG, 1, parse=_parse_positive), a("shortscale", vt.CONFIG, 1, parse=_parse_positive)), vt.NUMERIC_MATRIX, cs,
            signature="scale(x, scale=1, longscale=1, shortscale=1)", description="Row-wise L1-normalization by `scale`; longscale/shortscale accepted for DSL compatibility but have no effect on BRAIN (measured 2026-09-29)."),
        "normalize": OperatorSpec("normalize", (a("x", vt.NUMERIC_MATRIX), a("useStd", vt.CONFIG, False), a("limit", vt.CONFIG, 0.0, parse=_parse_nonneg)), vt.NUMERIC_MATRIX, cs,
            signature="normalize(x, useStd=false, limit=0.0)", description="Subtract cross-sectional mean; useStd=true also divides by std."),
        "winsorize": OperatorSpec("winsorize", (a("x", vt.NUMERIC_MATRIX), a("std", vt.CONFIG, 4, parse=_parse_positive)), vt.NUMERIC_MATRIX, cs,
            signature="winsorize(x, std=4)", description="Clip values outside +/- std standard deviations to the boundary."),
        "quantile": OperatorSpec("quantile", (a("x", vt.NUMERIC_MATRIX), a("driver", vt.CONFIG, "gaussian", allowed=_DRIVERS), a("sigma", vt.CONFIG, 1.0, parse=_parse_positive)), vt.NUMERIC_MATRIX, cs,
            signature="quantile(x, driver=gaussian, sigma=1.0)", description="Rank (position-1)/(n-1), shift into [1/n, 1-1/n], then map onto the chosen distribution (gaussian/cauchy/uniform); sigma scales output only."),
        "group_rank": OperatorSpec("group_rank", (a("x", vt.NUMERIC_MATRIX), a("g", vt.GROUP_FIELD)), vt.NUMERIC_MATRIX, grp,
            signature="group_rank(x, g)", description="Percentile rank within each group per day."),
        "group_neutralize": OperatorSpec("group_neutralize", (a("x", vt.NUMERIC_MATRIX), a("g", vt.GROUP_FIELD)), vt.NUMERIC_MATRIX, grp,
            signature="group_neutralize(x, g)", description="Subtract per-group daily mean (remove group effects)."),
        "group_scale": OperatorSpec("group_scale", (a("x", vt.NUMERIC_MATRIX), a("g", vt.GROUP_FIELD)), vt.NUMERIC_MATRIX, grp,
            signature="group_scale(x, g)", description="Min-max scale within each group to [0,1]."),
        "group_zscore": OperatorSpec("group_zscore", (a("x", vt.NUMERIC_MATRIX), a("g", vt.GROUP_FIELD)), vt.NUMERIC_MATRIX, grp,
            signature="group_zscore(x, g)", description="Z-score within each group."),
        "group_mean": OperatorSpec("group_mean", (a("x", vt.NUMERIC_MATRIX), a("weight", vt.NUMERIC_MATRIX), a("g", vt.GROUP_FIELD)), vt.NUMERIC_MATRIX, grp,
            signature="group_mean(x, weight, g)", description="Weighted harmonic mean within each group (sum(weight) / sum(weight / x))."),
        "group_backfill": OperatorSpec("group_backfill", (a("x", vt.NUMERIC_MATRIX), a("g", vt.GROUP_FIELD), a("d", vt.SCALAR), a("std", vt.CONFIG, 4.0, parse=_parse_positive)), vt.NUMERIC_MATRIX, grp, lookback_arg_index=2,
            signature="group_backfill(x, g, d, std=4.0)", description="Fill NaN using the group's winsorized mean within a d-day window (values beyond std stdevs from the mean are clipped before averaging)."),
        "ts_delay": OperatorSpec("ts_delay", (a("x", vt.NUMERIC_MATRIX), a("d", vt.SCALAR)), vt.NUMERIC_MATRIX, ts, lookback_arg_index=1,
            signature="ts_delay(x, d)", description="Shift data backward by d trading days."),
        "ts_delta": OperatorSpec("ts_delta", (a("x", vt.NUMERIC_MATRIX), a("d", vt.SCALAR)), vt.NUMERIC_MATRIX, ts, lookback_arg_index=1,
            signature="ts_delta(x, d)", description="Change over d trading days."),
        "ts_mean": OperatorSpec("ts_mean", (a("x", vt.NUMERIC_MATRIX), a("d", vt.SCALAR)), vt.NUMERIC_MATRIX, ts, lookback_arg_index=1,
            signature="ts_mean(x, d)", description="Rolling mean over d trading days per symbol."),
        "ts_sum": OperatorSpec("ts_sum", (a("x", vt.NUMERIC_MATRIX), a("d", vt.SCALAR)), vt.NUMERIC_MATRIX, ts, lookback_arg_index=1,
            signature="ts_sum(x, d)", description="Rolling sum over d trading days per symbol."),
        "ts_std_dev": OperatorSpec("ts_std_dev", (a("x", vt.NUMERIC_MATRIX), a("d", vt.SCALAR)), vt.NUMERIC_MATRIX, ts, lookback_arg_index=1,
            signature="ts_std_dev(x, d)", description="Rolling standard deviation over d trading days per symbol."),
        "ts_rank": OperatorSpec("ts_rank", (a("x", vt.NUMERIC_MATRIX), a("d", vt.SCALAR), a("constant", vt.CONFIG, 0, parse=_parse_real)), vt.NUMERIC_MATRIX, ts, lookback_arg_index=1,
            signature="ts_rank(x, d, constant=0)", description="Normalized rank of x's current value within the d-day window: (position-1)/(valid_count-1) where position is x's 1-indexed ascending rank in the window (ties averaged), shifted by constant."),
        "ts_corr": OperatorSpec("ts_corr", (a("x", vt.NUMERIC_MATRIX), a("y", vt.NUMERIC_MATRIX), a("d", vt.SCALAR)), vt.NUMERIC_MATRIX, ts, lookback_arg_index=2,
            signature="ts_corr(x, y, d)", description="Rolling correlation between two series over d trading days."),
        "ts_backfill": OperatorSpec("ts_backfill", (a("x", vt.NUMERIC_MATRIX), a("lookback", vt.SCALAR), a("k", vt.CONFIG, 1, parse=_parse_int_range(1, None))), vt.NUMERIC_MATRIX, ts, lookback_arg_index=1,
            signature="ts_backfill(x, lookback=d, k=1)", description="Fill NaN with the k-th most recent non-NaN value within the lookback window."),
        "hump": OperatorSpec("hump", (a("x", vt.NUMERIC_MATRIX), a("hump", vt.CONFIG, 0.01, parse=_parse_nonneg)), vt.NUMERIC_MATRIX, ts,
            signature="hump(x, hump=0.01)", description="Cross-sectional turnover control: hold unless the change exceeds hump * sum(abs(x), across the universe) for the day, then move by exactly that limit."),
        "ts_av_diff": OperatorSpec("ts_av_diff", (a("x", vt.NUMERIC_MATRIX), a("d", vt.SCALAR)), vt.NUMERIC_MATRIX, ts, lookback_arg_index=1,
            signature="ts_av_diff(x, d)", description="x - ts_mean(x, d), ignoring NaN."),
        "ts_scale": OperatorSpec("ts_scale", (a("x", vt.NUMERIC_MATRIX), a("d", vt.SCALAR), a("constant", vt.CONFIG, 0, parse=_parse_real)), vt.NUMERIC_MATRIX, ts, lookback_arg_index=1,
            signature="ts_scale(x, d, constant=0)", description="Min-max scale within the d-day rolling window to [0,1], plus constant."),
        "ts_zscore": OperatorSpec("ts_zscore", (a("x", vt.NUMERIC_MATRIX), a("d", vt.SCALAR)), vt.NUMERIC_MATRIX, ts, lookback_arg_index=1,
            signature="ts_zscore(x, d)", description="(x - ts_mean(x,d)) / ts_std_dev(x,d)."),
        "kth_element": OperatorSpec("kth_element", (a("x", vt.NUMERIC_MATRIX), a("d", vt.SCALAR), a("k", vt.SCALAR), a("ignore", vt.CONFIG, "NaN", parse=_parse_ignore)), vt.NUMERIC_MATRIX, ts, lookback_arg_index=1,
            signature='kth_element(x, d, k, ignore="NaN")', description="The k-th most recent value in the d-day window, skipping values listed in ignore (space-separated, e.g. \"NaN 0\"; NaN is case-insensitive)."),
        "ts_arg_max": OperatorSpec("ts_arg_max", (a("x", vt.NUMERIC_MATRIX), a("d", vt.SCALAR)), vt.NUMERIC_MATRIX, ts, lookback_arg_index=1,
            signature="ts_arg_max(x, d)", description="Days-ago position of the window's maximum value (0 = today)."),
        "ts_arg_min": OperatorSpec("ts_arg_min", (a("x", vt.NUMERIC_MATRIX), a("d", vt.SCALAR)), vt.NUMERIC_MATRIX, ts, lookback_arg_index=1,
            signature="ts_arg_min(x, d)", description="Days-ago position of the window's minimum value (0 = today)."),
        "ts_count_nans": OperatorSpec("ts_count_nans", (a("x", vt.NUMERIC_MATRIX), a("d", vt.SCALAR)), vt.NUMERIC_MATRIX, ts, lookback_arg_index=1,
            signature="ts_count_nans(x, d)", description="Count of NaN within the d-day window."),
        "ts_covariance": OperatorSpec("ts_covariance", (a("y", vt.NUMERIC_MATRIX), a("x", vt.NUMERIC_MATRIX), a("d", vt.SCALAR)), vt.NUMERIC_MATRIX, ts, lookback_arg_index=2,
            signature="ts_covariance(y, x, d)", description="Rolling sample covariance (ddof=1) between y and x over the d-day window."),
        "ts_product": OperatorSpec("ts_product", (a("x", vt.NUMERIC_MATRIX), a("d", vt.SCALAR)), vt.NUMERIC_MATRIX, ts, lookback_arg_index=1,
            signature="ts_product(x, d)", description="Rolling product over the d-day window."),
        "ts_quantile": OperatorSpec("ts_quantile", (a("x", vt.NUMERIC_MATRIX), a("d", vt.SCALAR), a("driver", vt.CONFIG, "gaussian", allowed=_DRIVERS)), vt.NUMERIC_MATRIX, ts, lookback_arg_index=1,
            signature="ts_quantile(x, d, driver=gaussian)", description="Standardizes x within the d-day window (zscore), maps it to a parametric rank via the normal CDF, then applies the chosen driver's (gaussian/uniform/cauchy) inverse-CDF; driver=gaussian collapses to the raw zscore."),
        "ts_regression": OperatorSpec("ts_regression", (a("y", vt.NUMERIC_MATRIX), a("x", vt.NUMERIC_MATRIX), a("d", vt.SCALAR), a("lag", vt.CONFIG, 0, parse=_parse_int_range(0, None)), a("rettype", vt.CONFIG, 0, parse=_parse_int_range(0, 9))), vt.NUMERIC_MATRIX, ts, lookback_arg_index=2,
            signature="ts_regression(y, x, d, lag=0, rettype=0)", description="Rolling OLS regression of y on x; rettype selects: 0=error term, 1=y-intercept, 2=slope, 3=y-estimate, 4=SSE, 5=SST, 6=R-squared, 7=MSE, 8=StdErr(slope), 9=StdErr(intercept)."),
        "last_diff_value": OperatorSpec("last_diff_value", (a("x", vt.NUMERIC_MATRIX), a("d", vt.SCALAR)), vt.NUMERIC_MATRIX, ts, lookback_arg_index=1,
            signature="last_diff_value(x, d)", description="Most recent value in the d-day window that differs from the current value."),
        "days_from_last_change": OperatorSpec("days_from_last_change", (a("x", vt.NUMERIC_MATRIX),), vt.NUMERIC_MATRIX, ts,
            signature="days_from_last_change(x)", description="Number of days since the value last changed."),
        "ts_step": OperatorSpec("ts_step", (a("d", vt.SCALAR),), vt.NUMERIC_MATRIX, ts,
            signature="ts_step(d)", description="Day counter: d on the first loaded day, 2d on the next, ... Same for every instrument. Typically ts_step(1) as the x of ts_regression."),
        "log": OperatorSpec("log", (a("x", vt.NUMERIC_MATRIX),), vt.NUMERIC_MATRIX, math,
            signature="log(x)", description="Natural logarithm."),
        "abs": OperatorSpec("abs", (a("x", vt.NUMERIC_MATRIX),), vt.NUMERIC_MATRIX, math,
            signature="abs(x)", description="Absolute value."),
        "signed_power": OperatorSpec("signed_power", (a("x", vt.NUMERIC_MATRIX), a("y", vt.NUMERIC_MATRIX)),
            vt.NUMERIC_MATRIX, math,
            signature="signed_power(x, y)", description="sign(x) * abs(x) ^ y; y may be a matrix."),
        "add": OperatorSpec("add", (a("x", vt.NUMERIC_MATRIX), a("y", vt.NUMERIC_MATRIX), a("filter", vt.CONFIG, False)),
            vt.NUMERIC_MATRIX, math, variadic=True, keyword_only=("filter",),
            signature="add(x, y, ..., filter=false)", description="Element-wise sum of 2+ inputs. filter=true treats NaN as 0 before adding."),
        "subtract": OperatorSpec("subtract", (a("x", vt.NUMERIC_MATRIX), a("y", vt.NUMERIC_MATRIX), a("filter", vt.CONFIG, False)),
            vt.NUMERIC_MATRIX, math, variadic=True, keyword_only=("filter",),
            signature="subtract(x, y, ..., filter=false)", description="Left-to-right subtraction of 2+ inputs: ((x - y) - ...). filter=true treats NaN as 0."),
        "multiply": OperatorSpec("multiply", (a("x", vt.NUMERIC_MATRIX), a("y", vt.NUMERIC_MATRIX), a("filter", vt.CONFIG, False)),
            vt.NUMERIC_MATRIX, math, variadic=True, keyword_only=("filter",),
            signature="multiply(x, y, ..., filter=false)", description="Element-wise product of 2+ inputs. filter=true treats NaN as 1."),
        "divide": OperatorSpec("divide", (a("x", vt.NUMERIC_MATRIX), a("y", vt.NUMERIC_MATRIX)), vt.NUMERIC_MATRIX, math,
            signature="divide(x, y)", description="Element-wise x / y. Division by zero yields 0."),
        "inverse": OperatorSpec("inverse", (a("x", vt.NUMERIC_MATRIX),), vt.NUMERIC_MATRIX, math,
            signature="inverse(x)", description="1 / x."),
        "max": OperatorSpec("max", (a("x", vt.NUMERIC_MATRIX), a("y", vt.NUMERIC_MATRIX)), vt.NUMERIC_MATRIX, math, variadic=True,
            signature="max(x, y, ...)", description="Element-wise maximum across 2+ inputs."),
        "min": OperatorSpec("min", (a("x", vt.NUMERIC_MATRIX), a("y", vt.NUMERIC_MATRIX)), vt.NUMERIC_MATRIX, math, variadic=True,
            signature="min(x, y, ...)", description="Element-wise minimum across 2+ inputs."),
        "power": OperatorSpec("power", (a("x", vt.NUMERIC_MATRIX), a("y", vt.NUMERIC_MATRIX), a("precise", vt.CONFIG, False)),
            vt.NUMERIC_MATRIX, math,
            signature="power(x, y, precise=false)", description="x raised to the power y (x ^ y); y may be a matrix. Negative x with fractional y gives NaN; precise is accepted and has no effect."),
        "sign": OperatorSpec("sign", (a("x", vt.NUMERIC_MATRIX),), vt.NUMERIC_MATRIX, math,
            signature="sign(x)", description="-1 / 0 / 1; NaN in, NaN out."),
        "sqrt": OperatorSpec("sqrt", (a("x", vt.NUMERIC_MATRIX),), vt.NUMERIC_MATRIX, math,
            signature="sqrt(x)", description="Square root; negative input yields NaN."),
        "reverse": OperatorSpec("reverse", (a("x", vt.NUMERIC_MATRIX),), vt.NUMERIC_MATRIX, math,
            signature="reverse(x)", description="-x."),
        "and": OperatorSpec("and", (a("x", vt.NUMERIC_MATRIX), a("y", vt.NUMERIC_MATRIX)), vt.NUMERIC_MATRIX, logical,
            signature="and(x, y)", description="Logical AND on numbers: true <=> value != 0 (so -1 is true). Returns 1.0/0.0; null if any input is null."),
        "or": OperatorSpec("or", (a("x", vt.NUMERIC_MATRIX), a("y", vt.NUMERIC_MATRIX)), vt.NUMERIC_MATRIX, logical,
            signature="or(x, y)", description="Logical OR on numbers: true <=> value != 0 (so -1 is true). Returns 1.0/0.0; null if any input is null."),
        "not": OperatorSpec("not", (a("x", vt.NUMERIC_MATRIX),), vt.NUMERIC_MATRIX, logical,
            signature="not(x)", description="Logical NOT on numbers: true <=> value != 0 (so not(-1) = 0). Returns 1.0/0.0; null if any input is null."),
        "if_else": OperatorSpec("if_else", (a("input1", vt.NUMERIC_MATRIX), a("input2", vt.NUMERIC_MATRIX), a("input3", vt.NUMERIC_MATRIX)), vt.NUMERIC_MATRIX, logical,
            signature="if_else(input1, input2, input3)", description="input2 where input1 != 0 (so -1 is true), else input3; null where input1 is null."),
        "less": OperatorSpec("less", (a("x", vt.NUMERIC_MATRIX), a("y", vt.NUMERIC_MATRIX)), vt.NUMERIC_MATRIX, logical,
            signature="less(x, y)", description="1.0 if x < y else 0.0, element-wise; null if either side is null."),
        "less_equal": OperatorSpec("less_equal", (a("x", vt.NUMERIC_MATRIX), a("y", vt.NUMERIC_MATRIX)), vt.NUMERIC_MATRIX, logical,
            signature="less_equal(x, y)", description="1.0 if x <= y else 0.0, element-wise; null if either side is null."),
        "greater": OperatorSpec("greater", (a("x", vt.NUMERIC_MATRIX), a("y", vt.NUMERIC_MATRIX)), vt.NUMERIC_MATRIX, logical,
            signature="greater(x, y)", description="1.0 if x > y else 0.0, element-wise; null if either side is null."),
        "greater_equal": OperatorSpec("greater_equal", (a("x", vt.NUMERIC_MATRIX), a("y", vt.NUMERIC_MATRIX)), vt.NUMERIC_MATRIX, logical,
            signature="greater_equal(x, y)", description="1.0 if x >= y else 0.0, element-wise; null if either side is null."),
        "equal": OperatorSpec("equal", (a("x", vt.NUMERIC_MATRIX), a("y", vt.NUMERIC_MATRIX)), vt.NUMERIC_MATRIX, logical,
            signature="equal(x, y)", description="1.0 if x == y else 0.0, element-wise; null if either side is null."),
        "not_equal": OperatorSpec("not_equal", (a("x", vt.NUMERIC_MATRIX), a("y", vt.NUMERIC_MATRIX)), vt.NUMERIC_MATRIX, logical,
            signature="not_equal(x, y)", description="1.0 if x != y else 0.0, element-wise; null if either side is null."),
        "is_nan": OperatorSpec("is_nan", (a("x", vt.NUMERIC_MATRIX),), vt.NUMERIC_MATRIX, logical,
            signature="is_nan(x)", description="1.0 where x is NaN/missing, else 0.0. Never null."),
        "bucket": OperatorSpec("bucket", (
                a("x", vt.NUMERIC_MATRIX),
                a("range", vt.CONFIG, None, parse=_parse_bucket_range),
                a("buckets", vt.CONFIG, None, parse=_parse_bucket_edges),
                a("skipBegin", vt.CONFIG, False), a("skipEnd", vt.CONFIG, False),
                a("skipBoth", vt.CONFIG, False), a("NaNGroup", vt.CONFIG, False)),
            vt.GROUP_FIELD, OperatorCategory.TRANSFORMATIONAL, check=_check_bucket,
            signature='bucket(x, range="start,end,step" | buckets="b1,b2,...", skipBegin=false, skipEnd=false, skipBoth=false, NaNGroup=false)',
            description="Group label from right-closed intervals. range: equal-width buckets 0..n-1 over (start, end] plus hidden buckets -1 (<= start) and n (> end). buckets: explicit boundaries, bucket 0 is <= b1 and bucket m is > bm. skipBegin/skipEnd/skipBoth turn the first/last bucket into NaN; NaNGroup puts NaN input in its own last bucket. Returns a GROUP_FIELD (a group label, not a numeric matrix) so it feeds straight into the canonical bucket -> densify -> group_* idiom."),
        "trade_when": OperatorSpec("trade_when", (a("x", vt.NUMERIC_MATRIX), a("y", vt.NUMERIC_MATRIX), a("z", vt.NUMERIC_MATRIX)), vt.NUMERIC_MATRIX, OperatorCategory.TRANSFORMATIONAL,
            signature="trade_when(x, y, z)", description="Take y when x > 0; hold the previous value otherwise; go flat (NaN) when z > 0 and stay flat until the next entry. z = -1 never exits."),
        "ts_decay_linear": OperatorSpec(
            name="ts_decay_linear",
            args=(
                ArgSpec("x", ValueType.NUMERIC_MATRIX),
                ArgSpec("d", ValueType.SCALAR),
                ArgSpec("dense", ValueType.CONFIG, default=True),
            ),
            returns=ValueType.NUMERIC_MATRIX,
            category=OperatorCategory.TIME_SERIES,
            lookback_arg_index=1,
            signature="ts_decay_linear(x, d, dense=true)",
            description=(
                "Trung bình có trọng số tuyến tính giảm dần trên cửa sổ d (gần nhất nặng nhất). "
                "Mặc định dense theo đo chuẩn R16-12≡R16-13, KHÔNG theo mô tả cũ; dense=false "
                "coi NaN trong cửa sổ là 0. KHÁC với setting `decay`: operator này nằm GIỮA biểu thức, "
                "setting nằm SAU normalize."
            ),
        ),
        "densify": OperatorSpec("densify", (a("x", vt.GROUP_FIELD),), vt.GROUP_FIELD, math,
            signature="densify(x)", description="Compress a many-bucket grouping field into a dense 0..n-1 mapping."),
        "pasteurize": OperatorSpec(
            name="pasteurize",
            args=(ArgSpec("x", ValueType.NUMERIC_MATRIX),),
            returns=ValueType.NUMERIC_MATRIX,
            category=OperatorCategory.TRANSFORMATIONAL,
            signature="pasteurize(x)",
            description=(
                "Gán null cho mã ngoài universe point-in-time của ngày đó. Mask đọc từ khung, "
                "không phải đối số. GHI CHÚ: catalog operator KHÔNG có mục cho pasteurize -- nó chỉ "
                "được mô tả trong How_to_choose_the_Simulation_Settings.md. Khoảng trống tài liệu đã biết."
            ),
        ),
    }
    unknown = set(_EXPLICIT_BASIS) - set(specs)
    if unknown:
        raise ValueError(f"luật nền khai cho operator không có trong registry: {sorted(unknown)}")
    for name, rule in _EXPLICIT_BASIS.items():
        if rule not in BASIS_RULES:
            raise ValueError(f"luật nền không hợp lệ {rule!r} cho {name}")
        specs[name] = replace(specs[name], basis=rule)
    return specs
