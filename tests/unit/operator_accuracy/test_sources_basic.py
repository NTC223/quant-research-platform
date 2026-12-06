from __future__ import annotations

import numpy as np
import pytest

from operator_accuracy.cases import all_cases
from operator_accuracy.compare import classify, compare
from operator_accuracy.core import Label, NotApplicable
from operator_accuracy.datasets.synthetic import build_scenario
from operator_accuracy.engine_runner import run_case
from operator_accuracy.gate import run_gate
from operator_accuracy.sources import all_sources
from operator_accuracy.sources.numpy_src import NumpySource
from operator_accuracy.sources.pandas_src import PandasSource
from operator_accuracy.sources.scipy_src import ScipySource
from operator_accuracy.tolerances import load_tolerances

SOURCES = [NumpySource(), ScipySource(), PandasSource()]


@pytest.mark.parametrize("src", SOURCES, ids=lambda s: s.id)
def test_gate_results_recorded(src):
    res = run_gate(src)
    assert res, "không operator nào được hỗ trợ"
    print({op: r.passed for op, r in sorted(res.items())})


from pathlib import Path
import yaml

KNOWN_CONFIG_PATH = Path(__file__).resolve().parents[3] / "packages" / "operator_accuracy" / "config" / "known_divergences.yaml"


@pytest.mark.parametrize("src", SOURCES, ids=lambda s: s.id)
def test_rw_clean_smoke_no_unexplained_mismatch(src):
    p = build_scenario("rw_clean", n_symbols=8, n_days=80)
    tol = load_tolerances()
    gate = run_gate(src)
    bad: list[tuple[str, float, float]] = []

    known_list: list[dict] = []
    if KNOWN_CONFIG_PATH.exists():
        with open(KNOWN_CONFIG_PATH, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
            known_list = data.get("divergences", [])

    for c in all_cases():
        if not c.smoke or not src.supports(c) or not gate.get(c.operator, None) or not gate[c.operator].passed:
            continue
        try:
            out = src.compute(c, p)
        except NotApplicable:
            continue

        c_tol = tol[c.tolerance]
        r = compare(run_case(c, p), out.value, c_tol)

        is_known = any(
            item.get("operator") == c.operator
            and item.get("case_id") == c.case_id
            and item.get("source") in ("*", src.id)
            for item in known_list
        )

        if classify(r, out, known=is_known) is Label.MISMATCH:
            bad.append((c.case_id, r.max_abs_err, r.mask_agreement))

    assert bad == [], bad
