from __future__ import annotations

import concurrent.futures
from dataclasses import dataclass
import multiprocessing
from pathlib import Path
import pickle
import subprocess
import sys
from typing import Any, Sequence

import numpy as np
import yaml

import alpha_dsl
from operator_accuracy.cases import OperatorCase
from operator_accuracy.compare import classify, compare, compare_partition
from operator_accuracy.core import Label, Level, NotApplicable, SourceOutput
from operator_accuracy.datasets.curated import insufficiency
from operator_accuracy.datasets.profile import profile
from operator_accuracy.engine_runner import run_case
from operator_accuracy.gate import GateResult, run_gate
from operator_accuracy.panel import Panel
from operator_accuracy.sources.base import Source
from operator_accuracy.tolerances import Tolerance, load_tolerances

KNOWN_CONFIG_PATH = Path(__file__).resolve().parent / "config" / "known_divergences.yaml"


@dataclass
class ResultRow:
    operator: str
    case_id: str
    expression: str
    scenario: str
    source: str
    source_version: str
    level: str
    core: str
    label: str
    n_rows: int
    n_compared: int
    mask_agreement: float
    max_abs_err: float
    max_rel_err: float
    rmse: float
    p99_abs_err: float
    norm_max_err: float
    nrmse: float
    raw_max_abs_err: float | None
    conventions: list[str]
    note: str
    engine_vs_definition: str = "—"
    category: str = ""


@dataclass
class RunResult:
    rows: list[ResultRow]
    gate: dict[str, dict[str, GateResult]]
    profiles: list[dict]
    environment: dict
    conventions: list[dict]


def _get_git_commit() -> str:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except Exception:
        pass
    return "unknown"


def _is_known_divergence(
    case: OperatorCase,
    source_id: str,
    scenario: str = "",
    known_list: list[dict] | None = None,
) -> tuple[bool, str, str]:
    if not known_list:
        return False, "", ""
    for item in known_list:
        op_match = item.get("operator") in ("*", case.operator)
        case_match = item.get("case_id") in ("*", case.case_id)
        src_match = item.get("source") in ("*", source_id)
        sc_val = item.get("scenario")
        sc_match = (sc_val is None) or (sc_val in ("*", scenario))
        if op_match and case_match and src_match and sc_match:
            return True, item.get("reason", ""), item.get("category", "")
    return False, "", ""


def run_one(
    case: OperatorCase,
    panel: Panel,
    scenario: str,
    source: Source,
    gate_ok: bool,
    tol: Tolerance,
    known: bool,
    engine_output: np.ndarray | None = None,
    conventions_collector: list[dict] | None = None,
    known_category: str = "",
) -> ResultRow:
    src_level = (
        source.level(case.operator).value
        if hasattr(source.level(case.operator), "value")
        else str(source.level(case.operator))
    )
    src_core = source.core(case.operator)
    src_ver = source.version() if source.available() else ""

    if not source.available():
        return ResultRow(
            operator=case.operator,
            case_id=case.case_id,
            expression=case.expression,
            scenario=scenario,
            source=source.id,
            source_version=src_ver,
            level=src_level,
            core=src_core,
            label=Label.NOT_INSTALLED.value,
            n_rows=panel.n_rows,
            n_compared=0,
            mask_agreement=float("nan"),
            max_abs_err=float("nan"),
            max_rel_err=float("nan"),
            rmse=float("nan"),
            p99_abs_err=float("nan"),
            norm_max_err=float("nan"),
            nrmse=float("nan"),
            raw_max_abs_err=None,
            conventions=[],
            note="Nguồn chưa được cài đặt trong môi trường hiện tại",
            engine_vs_definition="—",
            category="",
        )

    if scenario.startswith("curated:"):
        insuff_msg = insufficiency(case.kind, case.params, panel)
        if insuff_msg is not None:
            return ResultRow(
                operator=case.operator,
                case_id=case.case_id,
                expression=case.expression,
                scenario=scenario,
                source=source.id,
                source_version=src_ver,
                level=src_level,
                core=src_core,
                label=Label.INSUFFICIENT_DATA.value,
                n_rows=panel.n_rows,
                n_compared=0,
                mask_agreement=float("nan"),
                max_abs_err=float("nan"),
                max_rel_err=float("nan"),
                rmse=float("nan"),
                p99_abs_err=float("nan"),
                norm_max_err=float("nan"),
                nrmse=float("nan"),
                raw_max_abs_err=None,
                conventions=[],
                note=insuff_msg,
                engine_vs_definition="—",
                category="",
            )

    if not source.supports(case):
        return ResultRow(
            operator=case.operator,
            case_id=case.case_id,
            expression=case.expression,
            scenario=scenario,
            source=source.id,
            source_version=src_ver,
            level=src_level,
            core=src_core,
            label=Label.NOT_APPLICABLE.value,
            n_rows=panel.n_rows,
            n_compared=0,
            mask_agreement=float("nan"),
            max_abs_err=float("nan"),
            max_rel_err=float("nan"),
            rmse=float("nan"),
            p99_abs_err=float("nan"),
            norm_max_err=float("nan"),
            nrmse=float("nan"),
            raw_max_abs_err=None,
            conventions=[],
            note="Toán tử hoặc tham số không được nguồn hỗ trợ",
            engine_vs_definition="—",
            category="",
        )

    if not gate_ok:
        return ResultRow(
            operator=case.operator,
            case_id=case.case_id,
            expression=case.expression,
            scenario=scenario,
            source=source.id,
            source_version=src_ver,
            level=src_level,
            core=src_core,
            label=Label.GATE_FAILED.value,
            n_rows=panel.n_rows,
            n_compared=0,
            mask_agreement=float("nan"),
            max_abs_err=float("nan"),
            max_rel_err=float("nan"),
            rmse=float("nan"),
            p99_abs_err=float("nan"),
            norm_max_err=float("nan"),
            nrmse=float("nan"),
            raw_max_abs_err=None,
            conventions=[],
            note="Nguồn trượt cổng kiểm định cho toán tử này",
            engine_vs_definition="—",
            category="",
        )

    try:
        out = source.compute(case, panel)
    except NotApplicable as e:
        return ResultRow(
            operator=case.operator,
            case_id=case.case_id,
            expression=case.expression,
            scenario=scenario,
            source=source.id,
            source_version=src_ver,
            level=src_level,
            core=src_core,
            label=Label.NOT_APPLICABLE.value,
            n_rows=panel.n_rows,
            n_compared=0,
            mask_agreement=float("nan"),
            max_abs_err=float("nan"),
            max_rel_err=float("nan"),
            rmse=float("nan"),
            p99_abs_err=float("nan"),
            norm_max_err=float("nan"),
            nrmse=float("nan"),
            raw_max_abs_err=None,
            conventions=[],
            note=str(e),
            engine_vs_definition="—",
            category="",
        )
    except Exception as e:
        return ResultRow(
            operator=case.operator,
            case_id=case.case_id,
            expression=case.expression,
            scenario=scenario,
            source=source.id,
            source_version=src_ver,
            level=src_level,
            core=src_core,
            label=Label.NOT_APPLICABLE.value,
            n_rows=panel.n_rows,
            n_compared=0,
            mask_agreement=float("nan"),
            max_abs_err=float("nan"),
            max_rel_err=float("nan"),
            rmse=float("nan"),
            p99_abs_err=float("nan"),
            norm_max_err=float("nan"),
            nrmse=float("nan"),
            raw_max_abs_err=None,
            conventions=[],
            note=f"{type(e).__name__}: {e}",
            engine_vs_definition="—",
            category="",
        )

    if engine_output is None:
        try:
            engine_output = run_case(case, panel)
        except Exception as e:
            return ResultRow(
                operator=case.operator,
                case_id=case.case_id,
                expression=case.expression,
                scenario=scenario,
                source=source.id,
                source_version=src_ver,
                level=src_level,
                core=src_core,
                label=Label.NOT_APPLICABLE.value,
                n_rows=panel.n_rows,
                n_compared=0,
                mask_agreement=float("nan"),
                max_abs_err=float("nan"),
                max_rel_err=float("nan"),
                rmse=float("nan"),
                p99_abs_err=float("nan"),
                norm_max_err=float("nan"),
                nrmse=float("nan"),
                raw_max_abs_err=None,
                conventions=[],
                note=f"engine: {type(e).__name__}: {e}",
                engine_vs_definition="—",
                category="",
            )

    if conventions_collector is not None and out.conventions:
        for c in out.conventions:
            conventions_collector.append({
                "source": source.id,
                "operator": case.operator,
                "name": c.name,
                "kind": c.kind,
                "formula": c.formula,
                "reason": c.reason,
            })

    if case.comparator == "partition":
        r = compare_partition(engine_output, out.value, panel.by_date())
    else:
        r = compare(engine_output, out.value, tol)

    raw_max_abs_err: float | None = None
    if out.raw is not None:
        if case.comparator == "partition":
            r_raw = compare_partition(engine_output, out.raw, panel.by_date())
        else:
            r_raw = compare(engine_output, out.raw, tol)
        raw_max_abs_err = r_raw.max_abs_err

    label = classify(r, out, known=known)

    if label == Label.KNOWN_DIVERGENCE:
        row_cat = known_category
    elif label == Label.MISMATCH:
        row_cat = "ap_luc_so_hoc" if scenario == "extreme" else "chua_phan_loai"
    else:
        row_cat = ""

    return ResultRow(
        operator=case.operator,
        case_id=case.case_id,
        expression=case.expression,
        scenario=scenario,
        source=source.id,
        source_version=src_ver,
        level=out.level.value if hasattr(out.level, "value") else str(out.level),
        core=out.core,
        label=label.value,
        n_rows=r.n_rows,
        n_compared=r.n_compared,
        mask_agreement=r.mask_agreement,
        max_abs_err=r.max_abs_err,
        max_rel_err=r.max_rel_err,
        rmse=r.rmse,
        p99_abs_err=r.p99_abs_err,
        norm_max_err=r.norm_max_err,
        nrmse=r.nrmse,
        raw_max_abs_err=raw_max_abs_err,
        conventions=[c.name for c in out.conventions],
        note="",
        engine_vs_definition="—",
        category=row_cat,
    )


_DEFAULT_SOURCES_CACHE: dict[str, Source] | None = None


def _serialize_source_ref(src: Source) -> Any:
    try:
        pickle.dumps(src)
        return src
    except Exception:
        return src.id


def _resolve_sources(source_refs: Sequence[Any]) -> list[Source]:
    global _DEFAULT_SOURCES_CACHE
    resolved: list[Source] = []
    for ref in source_refs:
        if isinstance(ref, Source):
            resolved.append(ref)
        elif isinstance(ref, str):
            if _DEFAULT_SOURCES_CACHE is None:
                from operator_accuracy.sources import all_sources
                _DEFAULT_SOURCES_CACHE = {src.id: src for src in all_sources()}
            if ref in _DEFAULT_SOURCES_CACHE:
                resolved.append(_DEFAULT_SOURCES_CACHE[ref])
            else:
                raise ValueError(f"Không thể dựng lại nguồn từ id '{ref}'")
        else:
            raise TypeError(f"Kiểu nguồn không hợp lệ: {type(ref)}")
    return resolved


def _run_case_job(
    case: OperatorCase,
    sc_name: str,
    panel: Panel,
    source_refs: Sequence[Any],
    gate_ok_map: dict[str, bool],
    known_divergences: list[dict],
    tolerances: dict[str, Tolerance],
) -> tuple[list[ResultRow], list[dict]]:
    sources = _resolve_sources(source_refs)
    is_curated = sc_name.startswith("curated:")
    job_rows: list[ResultRow] = []
    job_conventions: list[dict] = []

    if is_curated:
        insuff_msg = insufficiency(case.kind, case.params, panel)
        if insuff_msg is not None:
            for src in sources:
                src_level = (
                    src.level(case.operator).value
                    if hasattr(src.level(case.operator), "value")
                    else str(src.level(case.operator))
                )
                job_rows.append(ResultRow(
                    operator=case.operator,
                    case_id=case.case_id,
                    expression=case.expression,
                    scenario=sc_name,
                    source=src.id,
                    source_version=src.version() if src.available() else "",
                    level=src_level,
                    core=src.core(case.operator),
                    label=Label.INSUFFICIENT_DATA.value,
                    n_rows=panel.n_rows,
                    n_compared=0,
                    mask_agreement=float("nan"),
                    max_abs_err=float("nan"),
                    max_rel_err=float("nan"),
                    rmse=float("nan"),
                    p99_abs_err=float("nan"),
                    norm_max_err=float("nan"),
                    nrmse=float("nan"),
                    raw_max_abs_err=None,
                    conventions=[],
                    note=insuff_msg,
                    engine_vs_definition="—",
                    category="",
                ))
            return job_rows, job_conventions

    engine_output: np.ndarray | None = None
    try:
        engine_output = run_case(case, panel)
    except Exception as e:
        engine_err_note = f"engine: {type(e).__name__}: {e}"
        for src in sources:
            src_level = (
                src.level(case.operator).value
                if hasattr(src.level(case.operator), "value")
                else str(src.level(case.operator))
            )
            if not src.available():
                src_label = Label.NOT_INSTALLED.value
                src_note = "Nguồn chưa được cài đặt trong môi trường hiện tại"
            elif not src.supports(case):
                src_label = Label.NOT_APPLICABLE.value
                src_note = "Toán tử hoặc tham số không được nguồn hỗ trợ"
            else:
                src_label = Label.NOT_APPLICABLE.value
                src_note = engine_err_note

            job_rows.append(ResultRow(
                operator=case.operator,
                case_id=case.case_id,
                expression=case.expression,
                scenario=sc_name,
                source=src.id,
                source_version=src.version() if src.available() else "",
                level=src_level,
                core=src.core(case.operator),
                label=src_label,
                n_rows=panel.n_rows,
                n_compared=0,
                mask_agreement=float("nan"),
                max_abs_err=float("nan"),
                max_rel_err=float("nan"),
                rmse=float("nan"),
                p99_abs_err=float("nan"),
                norm_max_err=float("nan"),
                nrmse=float("nan"),
                raw_max_abs_err=None,
                conventions=[],
                note=src_note,
                engine_vs_definition="—",
                category="",
            ))
        return job_rows, job_conventions

    c_tol = tolerances[case.tolerance]

    for src in sources:
        gate_ok = gate_ok_map.get(src.id, False)

        is_known, reason, cat = _is_known_divergence(case, src.id, sc_name, known_divergences)

        row = run_one(
            case=case,
            panel=panel,
            scenario=sc_name,
            source=src,
            gate_ok=gate_ok,
            tol=c_tol,
            known=is_known,
            engine_output=engine_output,
            conventions_collector=job_conventions,
            known_category=cat,
        )
        if is_known and row.label == Label.KNOWN_DIVERGENCE.value and not row.note:
            row.note = reason

        job_rows.append(row)

    return job_rows, job_conventions


def run_benchmark(
    scenarios: list[tuple[str, Panel]],
    sources: list[Source],
    cases: list[OperatorCase],
    known_divergences: list[dict] | None = None,
    workers: int = 1,
) -> RunResult:
    tolerances = load_tolerances()

    if known_divergences is None:
        if KNOWN_CONFIG_PATH.exists():
            with open(KNOWN_CONFIG_PATH, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
                known_divergences = data.get("divergences", [])
        else:
            known_divergences = []

    profiles: list[dict] = [profile(p, name) for name, p in scenarios]

    gate_results: dict[str, dict[str, GateResult]] = {}
    for src in sources:
        if src.available():
            gate_results[src.id] = run_gate(src)
        else:
            gate_results[src.id] = {}

    rows: list[ResultRow] = []
    conventions_collector: list[dict] = []

    if workers <= 1:
        for sc_name, p in scenarios:
            for case in cases:
                gate_ok_map = {
                    src.id: bool(gate_results.get(src.id, {}).get(case.operator, GateResult(False, 0, [])).passed)
                    for src in sources
                }
                job_rows, job_convs = _run_case_job(
                    case=case,
                    sc_name=sc_name,
                    panel=p,
                    source_refs=sources,
                    gate_ok_map=gate_ok_map,
                    known_divergences=known_divergences,
                    tolerances=tolerances,
                )
                rows.extend(job_rows)
                conventions_collector.extend(job_convs)
    else:
        source_refs = [_serialize_source_ref(s) for s in sources]
        ctx = multiprocessing.get_context("spawn")
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers, mp_context=ctx) as executor:
            futures = []
            for sc_name, p in scenarios:
                for case in cases:
                    gate_ok_map = {
                        src.id: bool(gate_results.get(src.id, {}).get(case.operator, GateResult(False, 0, [])).passed)
                        for src in sources
                    }
                    fut = executor.submit(
                        _run_case_job,
                        case=case,
                        sc_name=sc_name,
                        panel=p,
                        source_refs=source_refs,
                        gate_ok_map=gate_ok_map,
                        known_divergences=known_divergences,
                        tolerances=tolerances,
                    )
                    futures.append(fut)

            for fut in futures:
                job_rows, job_convs = fut.result()
                rows.extend(job_rows)
                conventions_collector.extend(job_convs)

    def_labels: dict[tuple[str, str], str] = {
        (r.case_id, r.scenario): r.label
        for r in rows
        if r.source == "definition"
    }

    for r in rows:
        if r.source != "definition" and r.label in (Label.MISMATCH.value, Label.KNOWN_DIVERGENCE.value):
            def_lbl = def_labels.get((r.case_id, r.scenario))
            if def_lbl in (Label.MATCH.value, Label.MATCH_WITH_SHIM.value):
                r.engine_vs_definition = "khớp"
            elif def_lbl in (Label.MISMATCH.value, Label.KNOWN_DIVERGENCE.value):
                r.engine_vs_definition = "lệch"
            else:
                r.engine_vs_definition = "—"
        else:
            r.engine_vs_definition = "—"

    rows.sort(key=lambda r: (r.operator, r.case_id, r.scenario, r.source))

    unique_conventions: list[dict] = []
    seen_convs = set()
    for c in conventions_collector:
        k = (c["source"], c["operator"], c["name"])
        if k not in seen_convs:
            seen_convs.add(k)
            unique_conventions.append(c)
    unique_conventions.sort(key=lambda x: (x["source"], x["operator"], x["name"]))

    environment = {
        "python": sys.version,
        "git_commit": _get_git_commit(),
        "operator_registry_version": getattr(alpha_dsl, "OPERATOR_REGISTRY_VERSION", "unknown"),
        "dsl_version": getattr(alpha_dsl, "DSL_VERSION", "unknown"),
        "sources": {src.id: src.version() for src in sources},
    }

    return RunResult(
        rows=rows,
        gate=gate_results,
        profiles=profiles,
        environment=environment,
        conventions=unique_conventions,
    )
