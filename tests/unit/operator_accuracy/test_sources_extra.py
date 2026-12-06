from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import pytest
import yaml

from operator_accuracy.cases import OperatorCase, all_cases
from operator_accuracy.compare import classify, compare
from operator_accuracy.core import Label, NotApplicable
from operator_accuracy.datasets.synthetic import build_scenario
from operator_accuracy.engine_runner import run_case
from operator_accuracy.gate import run_gate
from operator_accuracy.panel import make_panel
from operator_accuracy.tolerances import load_tolerances

KNOWN_CONFIG_PATH = (
    Path(__file__).resolve().parents[3]
    / "packages"
    / "operator_accuracy"
    / "config"
    / "known_divergences.yaml"
)

EXTRA_SOURCE_IDS = ["bottleneck", "talib", "statsmodels"]


@pytest.fixture(params=EXTRA_SOURCE_IDS)
def extra_source(request):
    src_id = request.param
    pytest.importorskip(src_id)

    if src_id == "bottleneck":
        from operator_accuracy.sources.bottleneck_src import BottleneckSource
        return BottleneckSource()
    elif src_id == "talib":
        from operator_accuracy.sources.talib_src import TalibSource
        return TalibSource()
    elif src_id == "statsmodels":
        from operator_accuracy.sources.statsmodels_src import StatsmodelsSource
        return StatsmodelsSource()
    raise ValueError(f"Không nhận diện được nguồn: {src_id}")


def test_gate_results_recorded(extra_source):
    res = run_gate(extra_source)
    assert res, "không operator nào được hỗ trợ"
    print(f"\nGate results for {extra_source.id}:")
    print({op: r.passed for op, r in sorted(res.items())})


def test_rw_clean_smoke_no_unexplained_mismatch(extra_source):
    p = build_scenario("rw_clean", n_symbols=8, n_days=80)
    tol = load_tolerances()
    gate = run_gate(extra_source)
    bad: list[tuple[str, float, float]] = []

    known_list: list[dict] = []
    if KNOWN_CONFIG_PATH.exists():
        with open(KNOWN_CONFIG_PATH, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
            known_list = data.get("divergences", [])

    for c in all_cases():
        if (
            not c.smoke
            or not extra_source.supports(c)
            or not gate.get(c.operator, None)
            or not gate[c.operator].passed
        ):
            continue
        try:
            out = extra_source.compute(c, p)
        except NotApplicable:
            continue

        c_tol = tol[c.tolerance]
        r = compare(run_case(c, p), out.value, c_tol)

        is_known = any(
            item.get("operator") == c.operator
            and item.get("case_id") == c.case_id
            and item.get("source") in ("*", extra_source.id)
            for item in known_list
        )

        if classify(r, out, known=is_known) is Label.MISMATCH:
            bad.append((c.case_id, r.max_abs_err, r.mask_agreement))

    assert bad == [], bad


def test_talib_nan_segment_prep():
    talib = pytest.importorskip("talib")
    from operator_accuracy.sources.talib_src import TalibSource

    v = [1.0, 2.0, 3.0, np.nan, 4.0, 5.0, 6.0, 7.0]
    p = make_panel(
        pl.DataFrame({
            "date": [dt.date(2024, 1, 1) + dt.timedelta(i) for i in range(8)],
            "security_id": ["A"] * 8,
            "x": v,
            "y": [0.0] * 8,
            "g": ["u"] * 8,
        })
    )
    out = TalibSource().compute(
        OperatorCase("m", "ts_mean", "ts_mean(x, 3)", {"d": 3}, "time_series"), p
    )
    assert out.value[2] == 2.0 and np.isnan(out.value[3:6]).all() and out.value[6] == 5.0 and out.value[7] == 6.0
    assert any(c.name == "segment_nan_free" for c in out.conventions)
