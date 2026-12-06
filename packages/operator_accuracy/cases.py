from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from alpha_dsl.registry import default_operator_specs

Kind = Literal["elementwise", "time_series", "cross_sectional", "group", "special"]

D_GRID: tuple[int, ...] = (5, 20, 60)

EXACT_OPERATORS: frozenset[str] = frozenset({
    "rank", "ts_rank", "group_rank", "densify", "bucket", "ts_arg_max",
    "ts_arg_min", "ts_count_nans", "sign", "is_nan", "and", "or", "not",
    "less", "less_equal", "greater", "greater_equal", "equal", "not_equal",
    "days_from_last_change", "ts_step",
})

ROLLING_MOMENT_OPERATORS: frozenset[str] = frozenset({
    "ts_regression", "ts_corr", "ts_covariance", "ts_zscore",
    "ts_quantile", "ts_std_dev",
})


@dataclass(frozen=True)
class OperatorCase:
    case_id: str
    operator: str
    expression: str
    params: dict[str, Any]
    kind: Kind
    comparator: Literal["elementwise", "partition"] = "elementwise"
    tolerance: str = "default"
    smoke: bool = False


def in_scope_operators() -> list[str]:
    specs = default_operator_specs()
    return sorted([op for op in specs.keys() if op not in ("vec_sum", "vec_avg")])


def _resolve_tolerance(op: str) -> str:
    if op in EXACT_OPERATORS:
        return "exact"
    if op in ROLLING_MOMENT_OPERATORS:
        return "rolling_moment"
    return "default"


def _generate_all_cases() -> list[OperatorCase]:
    cases: list[OperatorCase] = []
    seen_smoke: set[str] = set()

    def add_case(
        case_id: str,
        operator: str,
        expression: str,
        params: dict[str, Any],
        kind: Kind,
        comparator: Literal["elementwise", "partition"] = "elementwise",
        tolerance: str | None = None,
    ) -> None:
        tol = tolerance or _resolve_tolerance(operator)
        is_smoke = operator not in seen_smoke
        if is_smoke:
            seen_smoke.add(operator)
        cases.append(OperatorCase(
            case_id=case_id,
            operator=operator,
            expression=expression,
            params=params,
            kind=kind,
            comparator=comparator,
            tolerance=tol,
            smoke=is_smoke,
        ))

    for op in ("abs", "sign", "sqrt", "log", "inverse", "reverse", "is_nan", "not"):
        add_case(f"{op}", op, f"{op}(x)", {}, "elementwise")

    for op in (
        "add", "subtract", "multiply", "divide", "max", "min", "and", "or",
        "less", "less_equal", "greater", "greater_equal", "equal", "not_equal"
    ):
        add_case(f"{op}", op, f"{op}(x, y)", {}, "elementwise")

    for op in ("add", "subtract", "multiply"):
        add_case(f"{op}[filter=true]", op, f"{op}(x, y, filter=true)", {"filter": True}, "elementwise")

    add_case("add[n_args=3]", "add", "add(x, y, x)", {"n_args": 3}, "elementwise")

    for op in ("power", "signed_power"):
        add_case(f"{op}[y=2]", op, f"{op}(x, 2)", {"y": 2}, "elementwise")
        add_case(f"{op}[y=0.5]", op, f"{op}(x, 0.5)", {"y": 0.5}, "elementwise")
        add_case(f"{op}[y=y]", op, f"{op}(x, y)", {}, "elementwise")

    add_case("if_else", "if_else", "if_else(x > y, x, y)", {}, "elementwise")

    add_case(
        "densify",
        "densify",
        "densify(g)",
        {},
        "cross_sectional",
        comparator="partition",
        tolerance="exact",
    )

    add_case("infix[add]", "add", "x + y", {}, "elementwise")
    add_case("infix[subtract]", "subtract", "x - y", {}, "elementwise")
    add_case("infix[multiply]", "multiply", "x * y", {}, "elementwise")
    add_case("infix[divide]", "divide", "x / y", {}, "elementwise")
    add_case("infix[power]", "power", "x ^ 2", {"y": 2}, "elementwise")
    add_case("infix[less]", "less", "x < y", {}, "elementwise")
    add_case("infix[reverse]", "reverse", "-x", {}, "elementwise")
    add_case("infix[not]", "not", "!x", {}, "elementwise")
    add_case("infix[if_else]", "if_else", "x > y ? x : y", {}, "elementwise")

    ts_std_ops = (
        "ts_mean", "ts_sum", "ts_std_dev", "ts_zscore", "ts_delay", "ts_delta",
        "ts_product", "ts_rank", "ts_arg_max", "ts_arg_min", "ts_count_nans",
        "ts_av_diff", "ts_scale", "last_diff_value"
    )
    for op in ts_std_ops:
        for d in D_GRID:
            add_case(f"{op}[d={d}]", op, f"{op}(x, {d})", {"d": d}, "time_series")

    for d in D_GRID:
        add_case(f"ts_decay_linear[d={d}]", "ts_decay_linear", f"ts_decay_linear(x, {d})", {"d": d}, "time_series")
        add_case(
            f"ts_decay_linear[d={d},dense=true]",
            "ts_decay_linear",
            f"ts_decay_linear(x, {d}, dense=true)",
            {"d": d, "dense": True},
            "time_series",
        )

    add_case("ts_rank[d=20,constant=0.5]", "ts_rank", "ts_rank(x, 20, constant=0.5)", {"d": 20, "constant": 0.5}, "time_series")
    add_case("ts_scale[d=20,constant=0.5]", "ts_scale", "ts_scale(x, 20, constant=0.5)", {"d": 20, "constant": 0.5}, "time_series")

    for d in D_GRID:
        add_case(f"ts_corr[d={d}]", "ts_corr", f"ts_corr(x, y, {d})", {"d": d}, "time_series")
        add_case(f"ts_covariance[d={d}]", "ts_covariance", f"ts_covariance(y, x, {d})", {"d": d}, "time_series")

    for d in D_GRID:
        for r in range(7):
            add_case(
                f"ts_regression[d={d},rettype={r}]",
                "ts_regression",
                f"ts_regression(y, x, {d}, rettype={r})",
                {"d": d, "rettype": r},
                "time_series",
            )
    for r in (0, 2, 3, 4, 5, 6):
        add_case(
            f"ts_regression[y_xt,d=20,rettype={r}]",
            "ts_regression",
            f"ts_regression(y, x_t, 20, rettype={r})",
            {"d": 20, "rettype": r},
            "time_series",
        )
    add_case(
        "ts_regression[d=20,lag=1,rettype=2]",
        "ts_regression",
        "ts_regression(y, x, 20, lag=1, rettype=2)",
        {"d": 20, "lag": 1, "rettype": 2},
        "time_series",
    )

    for d in D_GRID:
        add_case(f"ts_quantile[d={d}]", "ts_quantile", f"ts_quantile(x, {d})", {"d": d}, "time_series")

    for d in D_GRID:
        add_case(f"ts_backfill[d={d}]", "ts_backfill", f"ts_backfill(x, {d})", {"d": d}, "time_series")
    add_case("ts_backfill[d=20,k=2]", "ts_backfill", "ts_backfill(x, 20, k=2)", {"d": 20, "k": 2}, "time_series")

    for d in D_GRID:
        add_case(f"kth_element[d={d},k=1]", "kth_element", f"kth_element(x, {d}, 1)", {"d": d, "k": 1}, "time_series")
    add_case(
        "kth_element[d=20,k=3,ignore=NaN_0]",
        "kth_element",
        'kth_element(x, 20, 3, ignore="NaN 0")',
        {"d": 20, "k": 3, "ignore": "NaN 0"},
        "time_series",
    )

    add_case("days_from_last_change", "days_from_last_change", "days_from_last_change(x)", {}, "time_series")
    add_case("ts_step[d=1]", "ts_step", "ts_step(1)", {"d": 1}, "time_series")

    add_case("hump", "hump", "hump(x)", {}, "special")
    add_case("hump[hump=0.1]", "hump", "hump(x, hump=0.1)", {"hump": 0.1}, "special")

    add_case("rank", "rank", "rank(x)", {}, "cross_sectional")
    add_case("rank[rate=0]", "rank", "rank(x, rate=0)", {"rate": 0}, "cross_sectional")

    add_case("zscore", "zscore", "zscore(x)", {}, "cross_sectional")

    add_case("scale", "scale", "scale(x)", {}, "cross_sectional")
    add_case("scale[scale=4]", "scale", "scale(x, scale=4)", {"scale": 4}, "cross_sectional")
    add_case(
        "scale[longscale=2,shortscale=3]",
        "scale",
        "scale(x, longscale=2, shortscale=3)",
        {"longscale": 2, "shortscale": 3},
        "cross_sectional",
    )

    add_case("normalize", "normalize", "normalize(x)", {}, "cross_sectional")
    add_case("normalize[useStd=true]", "normalize", "normalize(x, useStd=true)", {"useStd": True}, "cross_sectional")
    add_case(
        "normalize[useStd=true,limit=1]",
        "normalize",
        "normalize(x, useStd=true, limit=1)",
        {"useStd": True, "limit": 1},
        "cross_sectional",
    )

    add_case("winsorize", "winsorize", "winsorize(x)", {}, "cross_sectional")
    add_case("winsorize[std=1]", "winsorize", "winsorize(x, std=1)", {"std": 1}, "cross_sectional")

    add_case("quantile", "quantile", "quantile(x)", {}, "cross_sectional")
    add_case("quantile[driver=uniform]", "quantile", "quantile(x, driver=uniform)", {"driver": "uniform"}, "cross_sectional")
    add_case("quantile[driver=cauchy]", "quantile", "quantile(x, driver=cauchy)", {"driver": "cauchy"}, "cross_sectional")

    add_case(
        "bucket[range=0,1,0.1]",
        "bucket",
        'bucket(rank(x), range="0,1,0.1")',
        {"range": "0,1,0.1"},
        "cross_sectional",
    )
    add_case(
        "bucket[buckets=0.2,0.5,0.7]",
        "bucket",
        'bucket(rank(x), buckets="0.2,0.5,0.7")',
        {"buckets": "0.2,0.5,0.7"},
        "cross_sectional",
    )

    add_case("pasteurize", "pasteurize", "pasteurize(x)", {}, "elementwise")

    add_case("group_mean[weight=1]", "group_mean", "group_mean(x, 1, g)", {"weight": 1}, "group")
    add_case("group_mean[weight=y]", "group_mean", "group_mean(x, y, g)", {"weight": "y"}, "group")

    for op in ("group_neutralize", "group_rank", "group_scale", "group_zscore"):
        add_case(f"{op}", op, f"{op}(x, g)", {}, "group")

    for d in D_GRID:
        add_case(f"group_backfill[d={d}]", "group_backfill", f"group_backfill(x, g, {d})", {"d": d}, "group")

    add_case("trade_when[cond_exit]", "trade_when", "trade_when(x > 0, y, x < -1)", {}, "special")
    add_case("trade_when[val_exit]", "trade_when", "trade_when(x > 0, y, -1)", {}, "special")

    return cases


_CACHED_CASES: list[OperatorCase] | None = None


def all_cases() -> list[OperatorCase]:
    global _CACHED_CASES
    if _CACHED_CASES is None:
        _CACHED_CASES = _generate_all_cases()
    return _CACHED_CASES


def smoke_cases() -> list[OperatorCase]:
    return [c for c in all_cases() if c.smoke]
