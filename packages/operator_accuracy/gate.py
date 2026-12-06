from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np

from operator_accuracy.cases import in_scope_operators
from operator_accuracy.compare import compare_partition
from operator_accuracy.gate_examples import GATE_EXAMPLES, GateExample
from operator_accuracy.panel import Panel, make_panel
from operator_accuracy.sources.base import Source


@dataclass
class GateResult:
    passed: bool
    checked: int
    failures: list[str]


def _evaluate_values(ex: GateExample, panel: Panel, values: np.ndarray) -> list[str]:
    if ex.case.comparator == "partition":
        ref_numeric = np.array([
            float(x) if x not in (None, "*") else np.nan for x in ex.expected
        ], dtype=np.float64)
        res = compare_partition(values, ref_numeric, panel.by_date())
        if not res.within_tolerance:
            return [f"{ex.example_id}: partition equivalence failed ({res.max_abs_err} violations)"]
        return []

    failures: list[str] = []
    for i, (v, exp) in enumerate(zip(values, ex.expected)):
        if exp == "*":
            continue
        if exp is None:
            if not np.isnan(v):
                failures.append(f"{ex.example_id} idx {i}: expected NaN, got {v}")
        else:
            if np.isnan(v):
                failures.append(f"{ex.example_id} idx {i}: expected {exp}, got NaN")
                continue
            exp_f = float(exp)
            k = len(exp.split(".")[1]) if "." in exp else 0
            tol = 0.5 * (10 ** -k) + 1e-12
            if abs(v - exp_f) > tol:
                failures.append(
                    f"{ex.example_id} idx {i}: expected {exp} (tol={tol:g}), got {v} (diff={abs(v - exp_f):g})"
                )
    return failures


def check_example(source: Source, ex: GateExample) -> GateResult | None:
    if not source.supports(ex.case):
        return None
    panel = make_panel(ex.frame)
    try:
        out = source.compute(ex.case, panel)
    except Exception as e:
        return GateResult(passed=False, checked=1, failures=[f"{ex.example_id}: compute exception: {e}"])

    failures = _evaluate_values(ex, panel, out.value)
    return GateResult(passed=(len(failures) == 0), checked=1, failures=failures)


def run_gate(source: Source) -> dict[str, GateResult]:
    results: dict[str, GateResult] = {}
    for op in in_scope_operators():
        op_examples = [ex for ex in GATE_EXAMPLES if ex.case.operator == op]
        if not op_examples:
            results[op] = GateResult(passed=False, checked=0, failures=["không có ví dụ cổng"])
            continue

        checked = 0
        failures: list[str] = []
        supported = False
        for ex in op_examples:
            res = check_example(source, ex)
            if res is not None:
                supported = True
                checked += res.checked
                failures.extend(res.failures)

        if not supported:
            results[op] = GateResult(passed=False, checked=0, failures=["nguồn không hỗ trợ ví dụ nào"])
        else:
            results[op] = GateResult(passed=(len(failures) == 0 and checked > 0), checked=checked, failures=failures)

    return results


def check_engine() -> list[str]:
    from operator_accuracy.engine_runner import run_case
    all_failures: list[str] = []
    for ex in GATE_EXAMPLES:
        panel = make_panel(ex.frame)
        try:
            values = run_case(ex.case, panel)
            failures = _evaluate_values(ex, panel, values)
            all_failures.extend(failures)
        except Exception as e:
            all_failures.append(f"{ex.example_id}: exception {e}")
    return all_failures
