from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml

from operator_accuracy.cases import smoke_cases
from operator_accuracy.datasets.synthetic import SCENARIOS, build_scenario
from operator_accuracy.runner import run_benchmark
from operator_accuracy.sources import all_sources

KNOWN_CONFIG_PATH = Path(__file__).resolve().parents[3] / "packages" / "operator_accuracy" / "config" / "known_divergences.yaml"
if KNOWN_CONFIG_PATH.exists():
    with open(KNOWN_CONFIG_PATH, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
        KNOWN = data.get("divergences", [])
else:
    KNOWN = []


@pytest.fixture(scope="module")
def result():
    sc = [(s, build_scenario(s, n_symbols=10, n_days=90)) for s in SCENARIOS]
    sources = [
        s for s in all_sources()
        if s.available() and (s.id != "qlib" or os.environ.get("OA_INCLUDE_QLIB") == "1")
    ]
    return run_benchmark(sc, sources, smoke_cases(), KNOWN)


def test_no_unexplained_mismatch(result):
    extreme_mismatches = [
        (r.source, r.case_id, r.scenario, r.max_abs_err)
        for r in result.rows
        if r.label == "MISMATCH" and r.scenario == "extreme"
    ]
    if extreme_mismatches:
        print(f"\n[INFO R12] Ghi nhận {len(extreme_mismatches)} ca lệch áp lực số học trên kịch bản extreme:")
        for m in extreme_mismatches:
            print(f"  - {m}")

    bad = [
        (r.case_id, r.scenario, r.source, r.norm_max_err, r.mask_agreement, r.engine_vs_definition)
        for r in result.rows
        if r.label == "MISMATCH" and r.scenario != "extreme"
    ]
    assert bad == [], bad


def test_definition_never_gate_failed(result):
    failed = [
        r for r in result.rows
        if r.source == "definition" and r.label == "GATE_FAILED"
    ]
    assert not failed, failed
