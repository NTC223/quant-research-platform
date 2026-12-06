from __future__ import annotations

import csv
import json
from pathlib import Path
import tempfile

import numpy as np
import polars as pl
import pytest

from operator_accuracy.cases import OperatorCase, smoke_cases
from operator_accuracy.core import Level, SourceOutput
from operator_accuracy.datasets.synthetic import build_scenario
from operator_accuracy.panel import make_panel
from operator_accuracy.runner import run_benchmark
from operator_accuracy.sources.base import Source
from operator_accuracy.sources.brain_src import BrainSource
from operator_accuracy.sources.definition import DefinitionSource


class Boom(Source):
    id = "boom"

    def version(self) -> str:
        return "0"

    def supports(self, case) -> bool:
        return True

    def level(self, op) -> Level:
        return Level.NATIVE

    def core(self, op) -> str:
        return "boom"

    def compute(self, case, panel):
        raise RuntimeError("nổ")


class Missing(Boom):
    id = "missing"

    def available(self) -> bool:
        return False


def _run(sources, n_days=80):
    sc = [("rw_clean", build_scenario("rw_clean", n_symbols=6, n_days=n_days))]
    return run_benchmark(sc, sources, smoke_cases())


def test_run_source_exception_isolated():
    res = _run([Boom(), DefinitionSource()])
    boom = [r for r in res.rows if r.source == "boom"]
    assert boom and all(r.label in ("NOT_APPLICABLE", "GATE_FAILED") for r in boom)
    assert any(r.source == "definition" and r.label in ("MATCH", "MATCH_WITH_SHIM") for r in res.rows)


def test_not_installed_rows():
    res = _run([Missing()])
    assert {r.label for r in res.rows} == {"NOT_INSTALLED"}


def test_insufficient_data_only_for_curated():
    p = build_scenario("rw_clean", n_symbols=6, n_days=12)
    cur = make_panel(p.frame)
    res = run_benchmark([("rw_clean", p), ("curated:x", cur)], [DefinitionSource()], smoke_cases())
    lab = {(r.scenario, r.case_id): r.label for r in res.rows}
    assert lab[("curated:x", "ts_mean[d=5]")] == "INSUFFICIENT_DATA"
    assert lab[("rw_clean", "ts_mean[d=5]")] != "INSUFFICIENT_DATA"


def test_environment_recorded():
    env = _run([DefinitionSource()]).environment
    assert {"python", "git_commit", "operator_registry_version", "sources"} <= set(env)


def test_brain_source_unavailable_when_file_missing():
    src = BrainSource(csv_path="/tmp/non_existent_brain_measurements.csv")
    assert not src.available()
    assert src.version() == ""


def test_brain_source_with_data():
    with tempfile.TemporaryDirectory() as tmpdir:
        csv_path = Path(tmpdir) / "brain_measurements.csv"
        df = pl.DataFrame({
            "operator": ["abs"],
            "expression": ["abs(x)"],
            "date": ["2020-01-01"],
            "symbol": ["S000"],
            "value": [42.0],
            "measured_on": ["2026-09-25"],
        })
        df.write_csv(csv_path)

        src = BrainSource(csv_path=csv_path)
        assert src.available()
        assert src.version() == "2026-09-25"

        cases = [c for c in smoke_cases() if c.operator == "abs"]
        assert len(cases) == 1
        case = cases[0]
        assert src.supports(case)

        p = build_scenario("rw_clean", n_symbols=2, n_days=2)
        out = src.compute(case, p)
        assert out.level == Level.EXTERNAL
        assert out.core == "wq-brain"

        assert out.value[0] == 42.0
        assert np.isnan(out.value[1:]).all()


class MismatchSource(Source):
    id = "mismatch_src"

    def version(self) -> str:
        return "1.0"

    def supports(self, case) -> bool:
        return case.operator == "abs"

    def level(self, op) -> Level:
        return Level.NATIVE

    def core(self, op) -> str:
        return "mock"

    def compute(self, case, panel):
        if panel.n_rows == 2:
            return SourceOutput(
                value=np.abs(panel.col("x")),
                raw=None,
                conventions=(),
                level=Level.NATIVE,
                core="mock",
            )
        arr = np.full(panel.n_rows, -999.0, dtype=np.float64)
        return SourceOutput(
            value=arr,
            raw=None,
            conventions=(),
            level=Level.NATIVE,
            core="mock",
        )


def test_known_divergence_scenario_filter():
    p_clean = build_scenario("rw_clean", n_symbols=2, n_days=5)
    p_ties = build_scenario("ties", n_symbols=2, n_days=5)

    cases = [c for c in smoke_cases() if c.operator == "abs"]
    known = [{
        "operator": "abs",
        "case_id": "abs",
        "source": "mismatch_src",
        "scenario": "ties",
        "reason": "chỉ bỏ qua trên ties",
        "approved_by": "gate",
        "date": "2026-09-25",
    }]

    src = MismatchSource()
    res = run_benchmark(
        [("rw_clean", p_clean), ("ties", p_ties)],
        [src],
        cases,
        known_divergences=known,
    )
    by_sc = {r.scenario: r.label for r in res.rows}
    assert by_sc["ties"] == "KNOWN_DIVERGENCE"
    assert by_sc["rw_clean"] == "MISMATCH"


def test_engine_called_only_once_on_error(monkeypatch):
    import operator_accuracy.runner as runner_mod

    calls = 0

    def mock_run_case(case, panel):
        nonlocal calls
        calls += 1
        raise ValueError("lỗi cú pháp engine giả lập")

    monkeypatch.setattr(runner_mod, "run_case", mock_run_case)

    class Unsupported(DefinitionSource):
        id = "unsupported"

        def supports(self, case) -> bool:
            return False

    p = build_scenario("rw_clean", n_symbols=2, n_days=5)
    case = [c for c in smoke_cases() if c.operator == "abs"][0]
    sources = [DefinitionSource(), MismatchSource(), Missing(), Unsupported()]

    res = run_benchmark([("rw_clean", p)], sources, [case])

    assert calls == 1
    assert len(res.rows) == 4
    by_src = {r.source: r for r in res.rows}
    assert by_src["definition"].label == "NOT_APPLICABLE"
    assert by_src["definition"].note == "engine: ValueError: lỗi cú pháp engine giả lập"
    assert by_src["mismatch_src"].label == "NOT_APPLICABLE"
    assert by_src["mismatch_src"].note == "engine: ValueError: lỗi cú pháp engine giả lập"
    assert by_src["missing"].label == "NOT_INSTALLED"
    assert by_src["missing"].note == "Nguồn chưa được cài đặt trong môi trường hiện tại"
    assert by_src["unsupported"].label == "NOT_APPLICABLE"
    assert by_src["unsupported"].note == "Toán tử hoặc tham số không được nguồn hỗ trợ"


def test_report_files_and_sections(tmp_path):
    from operator_accuracy.report import write_report

    res = _run([DefinitionSource()])
    paths = write_report(res, tmp_path)

    assert set(paths.keys()) == {"md", "csv", "json"}
    assert paths["md"].exists() and paths["csv"].exists() and paths["json"].exists()

    md = paths["md"].read_text(encoding="utf-8")
    for h in ("Hồ sơ dữ liệu", "Bảng tóm tắt", "Bảng chi tiết", "Bảng quy ước", "Cổng", "MISMATCH", "Chú thích phương pháp"):
        assert h in md, f"Thiếu đề mục bắt buộc: {h}"
    assert "Sai số chuẩn hoá lớn nhất" in md
    assert "Bảng tổng hợp nguyên nhân" in md

    rows = list(csv.DictReader(paths["csv"].open(encoding="utf-8")))
    assert rows and {"operator", "source", "label", "max_abs_err", "norm_max_err", "engine_vs_definition", "category"} <= set(rows[0])

    with open(paths["json"], "r", encoding="utf-8") as f:
        data = json.load(f)
    assert {"rows", "gate", "profiles", "environment", "conventions"} <= set(data.keys())
    assert len(data["rows"]) == len(res.rows)


def test_report_deterministic(tmp_path):
    from operator_accuracy.report import write_report

    a = write_report(_run([DefinitionSource()]), tmp_path / "a")
    b = write_report(_run([DefinitionSource()]), tmp_path / "b")

    strip = lambda p: [l for l in p.read_text(encoding="utf-8").splitlines() if "generated_at" not in l]
    assert strip(a["md"]) == strip(b["md"])
    assert a["csv"].read_text(encoding="utf-8") == b["csv"].read_text(encoding="utf-8")


def test_run_id_format():
    from operator_accuracy.report import run_id

    res = _run([DefinitionSource()])
    rid = run_id(res)
    parts = rid.split("-")
    assert len(parts) >= 4
    assert parts[0].isdigit() and len(parts[0]) == 4
    assert parts[1].isdigit() and len(parts[1]) == 2
    assert parts[2].isdigit() and len(parts[2]) == 2
    assert parts[-1] == "synthetic"


def test_report_extreme_and_unconfirmed_v_notes(tmp_path):
    from operator_accuracy.report import write_report

    sc_clean = build_scenario("rw_clean", n_symbols=2, n_days=10)
    sc_extreme = build_scenario("extreme", n_symbols=2, n_days=10)

    cases = [c for c in smoke_cases() if c.operator in ("abs", "ts_delay", "ts_delta")]
    src = MismatchSource()
    res = run_benchmark([("rw_clean", sc_clean), ("extreme", sc_extreme)], [src], cases)

    paths = write_report(res, tmp_path)
    md = paths["md"].read_text(encoding="utf-8")

    assert "ngữ nghĩa chưa xác nhận (V-1)" in md
    assert "ngữ nghĩa chưa xác nhận (V-2)" in md

    assert "áp lực số học" in md or "extreme" in md


class GateNoExamplesSource(Source):
    id = "gate_no_ex_src"

    def version(self) -> str:
        return "1.0"

    def supports(self, case: OperatorCase) -> bool:
        return case.case_id == "abs_target_case"

    def level(self, op: str) -> Level:
        return Level.NATIVE

    def core(self, op: str) -> str:
        return "dummy"

    def compute(self, case: OperatorCase, panel):
        return SourceOutput(value=panel.col("x"), raw=None, conventions=(), level=Level.NATIVE, core="dummy")


def test_gate_failed_with_checked_zero_in_report(tmp_path):
    from operator_accuracy.report import write_report

    src = GateNoExamplesSource()
    target_case = OperatorCase(
        case_id="abs_target_case",
        operator="abs",
        expression="abs(x)",
        params={},
        kind="elementwise",
    )
    p = build_scenario("rw_clean", n_symbols=2, n_days=5)
    res = run_benchmark([("rw_clean", p)], [src], [target_case])

    assert any(r.source == "gate_no_ex_src" and r.label == "GATE_FAILED" for r in res.rows)

    paths = write_report(res, tmp_path)
    md = paths["md"].read_text(encoding="utf-8")

    assert "## Cổng" in md
    assert "`gate_no_ex_src`" in md
    assert "`abs`" in md
    assert "| `gate_no_ex_src` | `abs` | 0 |" in md
    assert "nguồn không hỗ trợ ví dụ nào" in md


def test_engine_vs_definition_and_category_classification():
    sc_clean = build_scenario("rw_clean", n_symbols=2, n_days=5)
    sc_extreme = build_scenario("extreme", n_symbols=2, n_days=5)

    cases = [c for c in smoke_cases() if c.operator == "abs"]
    known = [{
        "operator": "abs",
        "case_id": "abs",
        "source": "mismatch_src",
        "scenario": "rw_clean",
        "category": "quy_uoc_thu_vien",
        "reason": "test known category",
        "approved_by": "gate",
        "date": "2026-09-25",
    }]

    res = run_benchmark(
        [("rw_clean", sc_clean), ("extreme", sc_extreme)],
        [DefinitionSource(), MismatchSource()],
        cases,
        known_divergences=known,
    )

    rows = {(r.source, r.scenario): r for r in res.rows}

    assert rows[("definition", "rw_clean")].label in ("MATCH", "MATCH_WITH_SHIM")
    assert rows[("definition", "rw_clean")].engine_vs_definition == "—"
    assert rows[("definition", "rw_clean")].category == ""

    assert rows[("mismatch_src", "rw_clean")].label == "KNOWN_DIVERGENCE"
    assert rows[("mismatch_src", "rw_clean")].category == "quy_uoc_thu_vien"
    assert rows[("mismatch_src", "rw_clean")].engine_vs_definition == "khớp"

    assert rows[("mismatch_src", "extreme")].label == "MISMATCH"
    assert rows[("mismatch_src", "extreme")].category == "ap_luc_so_hoc"
    assert rows[("mismatch_src", "extreme")].engine_vs_definition == "khớp"


def test_parallel_workers_identical_to_single_worker():
    from dataclasses import asdict
    import math

    sc1 = build_scenario("rw_clean", n_symbols=2, n_days=10)
    sc2 = build_scenario("extreme", n_symbols=2, n_days=10)
    cases = smoke_cases()
    sources = [DefinitionSource(), MismatchSource()]

    res1 = run_benchmark([("rw_clean", sc1), ("extreme", sc2)], sources, cases, workers=1)
    res2 = run_benchmark([("rw_clean", sc1), ("extreme", sc2)], sources, cases, workers=2)

    assert len(res1.rows) == len(res2.rows)
    for r1, r2 in zip(res1.rows, res2.rows):
        d1 = asdict(r1)
        d2 = asdict(r2)
        assert d1.keys() == d2.keys()
        for k in d1:
            v1 = d1[k]
            v2 = d2[k]
            if isinstance(v1, float) and isinstance(v2, float) and math.isnan(v1) and math.isnan(v2):
                continue
            assert v1 == v2, f"Sai lệch trường '{k}' tại ({r1.operator}, {r1.case_id}, {r1.scenario}, {r1.source}): {v1!r} != {v2!r}"


