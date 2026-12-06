from __future__ import annotations

import os
from pathlib import Path

import pytest

from scripts.dev.pool_scale_bench import (
    generate_synthetic_alphas,
    get_field_catalog,
    run_scale_bench,
)


@pytest.fixture
def catalog():
    return get_field_catalog()


def test_synthetic_alphas_generation(catalog):
    alphas_10, stats_10 = generate_synthetic_alphas(10, catalog)
    assert len(alphas_10) == 10
    assert stats_10["n_alphas"] == 10
    assert stats_10["distinct_expressions"] == 10
    assert stats_10["dedup_ratio"] > 0.0

    alphas_100, stats_100 = generate_synthetic_alphas(100, catalog)
    assert len(alphas_100) == 100
    assert stats_100["n_alphas"] == 100
    assert stats_100["distinct_expressions"] == 100
    assert 0.50 <= stats_100["dedup_ratio"] <= 0.85

    for aid, a in alphas_10.items():
        assert "artifact" in a
        art = a["artifact"]
        assert "dag" in art
        assert "nodes" in art["dag"]
        assert "outputs" in art["dag"]
        assert f"{aid}.final" in art["dag"]["outputs"] or aid in art["dag"]["outputs"]


def test_dry_run_scale_bench_runners_1(catalog):
    summary = run_scale_bench(
        n=5,
        runners=1,
        batch_ram_gb=0.001,
        dry_run=True,
    )
    assert summary["n_alphas"] == 5
    assert summary["runners"] == 1
    assert summary["dry_run"] is True

    pa = summary["phases"]["phase_a"]
    assert pa["duration_s"] >= 0.0
    assert pa["batches_count"] >= 1

    pb = summary["phases"]["phase_b"]
    assert pb["wall_duration_s"] >= 0.0
    assert len(pb["batches"]) == pa["batches_count"]

    pc = summary["phases"]["phase_c"]
    assert pc["drafts_gathered"] == 5

    assert summary["overall"]["peak_rss_mb"] > 0.0
    assert summary["overall"]["peak_cache_size_bytes"] >= 0


def _compute_multi_batch_budget(n: int, catalog: Any) -> float:
    from alpha_dsl import DAG, merge_dags
    from app.pool.batch_plan import est_subgraph_ram_gb
    from app.pool.night import _resolve_alphas, _merge_basis, tail_rows_needed, output_tail_rows
    from scripts.dev.pool_scale_bench import build_dry_run_frame

    alphas, _ = generate_synthetic_alphas(n, catalog)
    resolved, u_specs, artifacts = _resolve_alphas(alphas)
    dags = {aid: DAG.from_dict(art["dag"]) for aid, art in artifacts.items()}
    merged = merge_dags(dags)
    merged_basis = _merge_basis(artifacts)
    mdag = merged.to_dict()
    frame = build_dry_run_frame()
    cells = len(frame)
    n_symbols = frame["security_id"].n_unique()
    days = frame["date"].n_unique()

    output_tail = {}
    for aid in artifacts:
        out_nid = merged.outputs.get(f"{aid}.final", merged.outputs.get(aid))
        if out_nid:
            output_tail[str(out_nid)] = output_tail_rows(resolved[aid])
    all_tail = tail_rows_needed(mdag, merged_basis, output_tail, days)

    single_ests = [
        est_subgraph_ram_gb(
            mdag,
            [merged.outputs.get(f"{aid}.final", merged.outputs.get(str(aid)))],
            cells=cells,
            grid_cols=17,
            basis=merged_basis,
            n_symbols=n_symbols,
            days=days,
            stack_tail=all_tail,
        )
        for aid in alphas
    ]
    max_single = max(single_ests)
    budget = max_single * 1.05
    all_outputs = [
        merged.outputs.get(f"{aid}.final", merged.outputs.get(str(aid)))
        for aid in alphas
    ]
    pool_est = est_subgraph_ram_gb(
        mdag,
        all_outputs,
        cells=cells,
        grid_cols=17,
        basis=merged_basis,
        n_symbols=n_symbols,
        days=days,
        stack_tail=all_tail,
    )
    assert budget < pool_est, f"Ngân sách {budget:.6f} phải nhỏ hơn ước lượng cả pool {pool_est:.6f} để ép nhiều lô"
    return budget


def test_dry_run_scale_bench_runners_2(catalog):
    batch_ram_gb = _compute_multi_batch_budget(10, catalog)
    summary = run_scale_bench(
        n=10,
        runners=2,
        batch_ram_gb=batch_ram_gb,
        dry_run=True,
        keep_cache=False,
    )
    assert summary["n_alphas"] == 10
    assert summary["runners"] == 2
    assert summary["phases"]["phase_c"]["drafts_gathered"] == 10
    assert summary["phases"]["phase_a"]["skipped_alphas"] == []

    cache_prefix = summary["cache_prefix"]
    assert not os.path.exists(cache_prefix) or len(os.listdir(cache_prefix)) == 0


def test_dry_run_keep_cache(catalog, tmp_path):
    custom_cache_dir = str(tmp_path / "bench_cache")
    summary = run_scale_bench(
        n=5,
        runners=1,
        batch_ram_gb=0.001,
        cache_dir=custom_cache_dir,
        dry_run=True,
        keep_cache=True,
    )
    cache_prefix = summary["cache_prefix"]
    assert os.path.exists(cache_prefix)
    assert len(os.listdir(cache_prefix)) > 0


def test_translate_101_examples():
    from scripts.dev.pool_bench_pools import translate_101

    assert translate_101("(-1 * correlation(open, volume, 10))") == "(-1 * ts_corr(open, volume, 10))"
    assert "ts_arg_max(close, 9)" in translate_101("Ts_ArgMax(close, 9.91)")
    assert "0.001" in translate_101("((high - low) + .001)")


def test_bench_phase_b_gets_only_batch_alphas(tmp_path, catalog):
    import json

    batch_ram_gb = _compute_multi_batch_budget(20, catalog)
    steps_path = tmp_path / "steps_batch_test.jsonl"
    summary = run_scale_bench(
        n=20,
        runners=2,
        batch_ram_gb=batch_ram_gb,
        dry_run=True,
        steps_jsonl=steps_path,
    )
    assert summary["phases"]["phase_a"]["skipped_alphas"] == []
    assert steps_path.exists()
    lines = [
        json.loads(line)
        for line in steps_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    batch_lines = [
        l for l in lines
        if l.get("phase") == "phase_b" and l.get("batch_no") is not None
    ]
    assert len(batch_lines) > 1, f"Cần ít nhất 2 lô để kiểm tra, thực tế: {len(batch_lines)}"

    total_batch_alphas = 0
    for bl in batch_lines:
        assert "alpha_count" in bl, "Dòng JSONL của lô thiếu khoá 'alpha_count'"
        assert "batch_alpha_count" in bl, "Dòng JSONL của lô thiếu khoá 'batch_alpha_count'"
        assert bl["alpha_count"] == bl["batch_alpha_count"]
        assert bl["alpha_count"] < 20
        total_batch_alphas += bl["alpha_count"]

    assert total_batch_alphas == 20

    for b in summary["phases"]["phase_b"]["batches"]:
        assert b["alpha_count"] == b["batch_alpha_count"]
        assert b["alpha_count"] < 20


def test_steps_jsonl_written_dry_run(tmp_path, catalog):
    import json

    batch_ram_gb = _compute_multi_batch_budget(10, catalog)
    steps_path = tmp_path / "steps.jsonl"
    summary = run_scale_bench(
        n=10,
        runners=1,
        batch_ram_gb=batch_ram_gb,
        dry_run=True,
        steps_jsonl=steps_path,
    )
    assert steps_path.exists()
    lines = [
        json.loads(line)
        for line in steps_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(lines) > 0

    pa_lines = [l for l in lines if l.get("step") == "phase_a"]
    assert len(pa_lines) >= 1
    for pal in pa_lines:
        assert "skipped_alphas" in pal

    eval_lines = [l for l in lines if l.get("step") == "evaluate_dag_asof_partial"]
    assert len(eval_lines) >= 1
    for el in eval_lines:
        assert "rss_mb" in el

    batch_lines = [
        l for l in lines
        if l.get("batch_no") is not None or "batch" in l.get("step", "")
    ]
    assert len(batch_lines) >= 1
    for bl in batch_lines:
        assert "cache_bytes_read" in bl
        assert "mart_bytes_read" in bl


def test_bench_records_skipped_alphas():
    summary = run_scale_bench(
        n=10,
        runners=1,
        batch_ram_gb=0.0001,
        dry_run=True,
        keep_cache=False,
    )
    pa = summary["phases"]["phase_a"]
    pc = summary["phases"]["phase_c"]
    assert len(pa["skipped_alphas"]) == 10
    assert set(pa["skipped_alphas"]) == set(range(10))
    assert pa["skipped_alphas_count"] == 10
    assert pc["drafts_gathered"] == 0


def test_bench_phase_a_spawn_pid_and_wave_no(tmp_path, catalog):
    import json
    import os

    steps_path = tmp_path / "steps_spawn_test.jsonl"
    batch_ram_gb = _compute_multi_batch_budget(50, catalog)
    summary = run_scale_bench(
        n=50,
        runners=1,
        batch_ram_gb=batch_ram_gb,
        dry_run=True,
        steps_jsonl=steps_path,
    )
    pa = summary["phases"]["phase_a"]
    assert "pid" in pa, "summary phases.phase_a thiếu khoá pid"
    assert pa["pid"] != os.getpid(), f"phase_a pid {pa['pid']} phải khác pid tiến trình mẹ {os.getpid()}"

    assert steps_path.exists()
    lines = [
        json.loads(line)
        for line in steps_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    wave_lines = [
        l for l in lines
        if l.get("phase") == "phase_a" and l.get("step") == "evaluate_dag_asof_partial"
    ]
    assert len(wave_lines) >= 1, "Cần có ít nhất một dòng JSONL đợt trong phase_a"
    for wl in wave_lines:
        assert "wave_no" in wl, "Dòng đợt pha A thiếu khoá 'wave_no'"
        assert isinstance(wl["wave_no"], int) and wl["wave_no"] >= 1
        assert "precomputed_count" in wl, "Dòng đợt pha A thiếu khoá 'precomputed_count'"
        assert isinstance(wl["precomputed_count"], int)
        assert "rss_before_mb" in wl, "Dòng đợt pha A thiếu khoá 'rss_before_mb'"
        assert wl["rss_before_mb"] is not None and wl["rss_before_mb"] > 0


