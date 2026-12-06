from __future__ import annotations

from pathlib import Path
import numpy as np
import pytest
import yaml

from operator_accuracy.cases import all_cases
from operator_accuracy.compare import classify, compare
from operator_accuracy.core import Label, NotApplicable
from operator_accuracy.datasets.synthetic import build_scenario
from operator_accuracy.engine_runner import run_case
from operator_accuracy.gate import run_gate
from operator_accuracy.sources.qlib_src import QlibSource
from operator_accuracy.tolerances import load_tolerances

src = QlibSource()
pytestmark = pytest.mark.skipif(not src.available(), reason=".venv-qlib chưa dựng")

KNOWN_CONFIG_PATH = (
    Path(__file__).resolve().parents[3]
    / "packages"
    / "operator_accuracy"
    / "config"
    / "known_divergences.yaml"
)


def test_qlib_gate_mean_passes_wma_fails():
    res = run_gate(src)
    assert res["ts_mean"].passed
    assert not res["ts_decay_linear"].passed


def test_qlib_core_per_operator():
    assert src.core("ts_regression") == "qlib-cython"
    assert src.core("ts_mean") == "pandas-cython"


def test_qlib_not_installed_when_missing(tmp_path, monkeypatch):
    from operator_accuracy.sources import qlib_src
    monkeypatch.setattr(qlib_src, "QLIB_PYTHON", tmp_path / "nope")
    assert not qlib_src.QlibSource().available()


def test_gate_results_recorded():
    res = run_gate(src)
    assert res, "không operator nào được hỗ trợ"
    print(f"\nGate results for {src.id}:")
    print({op: r.passed for op, r in sorted(res.items())})


def test_rw_clean_smoke_no_unexplained_mismatch():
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
        if (
            not c.smoke
            or not src.supports(c)
            or not gate.get(c.operator, None)
            or not gate[c.operator].passed
        ):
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


def test_qlib_worker_groups_by_the_same_key_the_parent_writes() -> None:
    from pathlib import Path

    from alpha_engine import ENTITY_KEY

    source = (Path(__file__).resolve().parents[3] / "packages/operator_accuracy/sources/qlib_worker.py").read_text(encoding="utf-8")
    assert f'df.groupby("{ENTITY_KEY}", sort=False)' in source
