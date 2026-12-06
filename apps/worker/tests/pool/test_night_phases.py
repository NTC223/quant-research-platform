from __future__ import annotations

import asyncio
import concurrent.futures
import datetime as dt
from pathlib import Path
import random
import tempfile
from typing import Any, Callable

import polars as pl
import pyarrow.fs as pafs
import pytest

from alpha_dsl import DAG, compile_alpha, load_catalog_dir, merge_dags
from alpha_engine import BASIS_PRICE_COL, BASIS_SPLIT_COL
from alpha_engine.asof_evaluator import cut_safe, evaluate_dag_asof, prune_dag
from alpha_engine.entity import ENTITY_KEY
from app.pool.batch_plan import BatchPlan
from app.pool.frame import _merge_basis
from app.pool.night import (
    _compute_specs_and_max_delay,
    _resolve_alphas,
    compute_draft_position,
    get_field_family,
    node_cache_key,
    phase_a,
    phase_c_partial,
    prepare_night_grid,
    run_batch,
)
from app.pool.night_cache import NightCache
from app.pool.partition import partition_pool
from app.pool.readiness import alpha_ready, fam_of_nodes, ready_through_by_family
from app.pool.runner import _finish_one_alpha
from app.pool.session import Night
from app.services.fields_needed import GROUP_COL_BY_NEUTRALIZATION, fields_needed as compute_fields_needed
from app.services.universe_mask import (
    decay_signal,
    neutralize_before_decay,
    restrict_to_universe,
)
from pipelines.modeling.build_log import BuildRow

ROOT = Path(__file__).resolve().parents[4]
CATALOG = load_catalog_dir(ROOT / "configs" / "fields")

D = dt.date(2026, 10, 20)
TARGET_DAY = dt.date(2026, 10, 21)
D_PREV = dt.date(2026, 10, 19)
SYMBOLS = ["AAPL", "MSFT", "GOOG", "AMZN", "META"]


@pytest.fixture
def fake_night() -> Night:
    return Night(session_d=D, target=TARGET_DAY)


@pytest.fixture
def fake_frame() -> pl.DataFrame:
    days = [dt.date(2026, 10, i) for i in range(5, 21)]
    rows = []
    for d in days:
        for i, s in enumerate(SYMBOLS):
            rows.append({
                "date": d,
                ENTITY_KEY: s,
                "close": 100.0 + i * 10.0 + (d.day - 5),
                "open": 99.0 + i * 10.0,
                "high": 105.0 + i * 10.0,
                "low": 95.0 + i * 10.0,
                "volume": 10000.0 + i * 500.0,
                "vwap": 101.0 + i * 10.0,
                "net_income": 500000.0 + i * 1000.0,
                "fed_funds_rate": 5.25,
                "vendor_sector": "Tech" if i < 3 else "Finance",
                "vendor_industry": "Software" if i < 2 else "Banking",
                "fama_industry": "Software" if i < 2 else "Banking",
                "in_top3000": True,
                "in_top500": (i < 3),
                "returns": 0.01 * (i + 1),
                BASIS_PRICE_COL: 1.0,
                BASIS_SPLIT_COL: 1.0,
            })
    return pl.DataFrame(rows)


@pytest.fixture
def fake_alphas() -> dict[str, Any]:
    return {
        "1": {
            "artifact": compile_alpha("ts_mean(ts_mean(close, 3) > 5, 5)", "1", field_catalog=CATALOG).to_dict(),
            "settings": {"neutralization": "none", "decay": 1, "pasteurize": "off", "universe": "TOP3000"},
        },
        "2": {
            "artifact": compile_alpha("close / net_income", "2", field_catalog=CATALOG).to_dict(),
            "settings": {"neutralization": "none", "decay": 1, "pasteurize": "off", "universe": "TOP3000"},
        },
        "3": {
            "artifact": compile_alpha("close * fed_funds_rate", "3", field_catalog=CATALOG).to_dict(),
            "settings": {"neutralization": "none", "decay": 1, "pasteurize": "off", "universe": "TOP3000"},
        },
        "4": {
            "artifact": compile_alpha("close / vwap", "4", field_catalog=CATALOG).to_dict(),
            "settings": {"neutralization": "none", "decay": 1, "pasteurize": "off", "universe": "TOP3000"},
        },
        "5": {
            "artifact": compile_alpha("rank(close)", "5", field_catalog=CATALOG).to_dict(),
            "settings": {"neutralization": "sector", "decay": 2, "pasteurize": "off", "universe": "TOP3000"},
        },
        "6": {
            "artifact": compile_alpha("ts_mean(ts_delta(close, 3), 5)", "6", field_catalog=CATALOG).to_dict(),
            "settings": {"neutralization": "none", "decay": 1, "pasteurize": "off", "universe": "TOP3000"},
        },
        "7": {
            "artifact": compile_alpha("rank(close)", "7", field_catalog=CATALOG).to_dict(),
            "settings": {"neutralization": "none", "decay": 1, "pasteurize": "off", "universe": "TOP3000"},
        },
        "8": {
            "artifact": compile_alpha("rank(close)", "8", field_catalog=CATALOG).to_dict(),
            "settings": {"neutralization": "none", "decay": 1, "pasteurize": "off", "universe": "TOP500"},
        },
    }


def reference_positions(
    *,
    night: Night,
    build: BuildRow,
    alphas: dict[str, Any],
    loader: Any,
    custom_mart_of: Callable[[str], str | None] | None = None,
) -> dict[str, pl.DataFrame]:
    resolved, u_specs, artifacts = _resolve_alphas(alphas)
    specs, max_delay = _compute_specs_and_max_delay(artifacts, resolved)
    dags = {aid: DAG.from_dict(art["dag"]) for aid, art in artifacts.items()}
    merged = merge_dags(dags)
    merged_basis = _merge_basis(artifacts)
    dag_dict = merged.to_dict()

    fam_map = fam_of_nodes(dag_dict, lambda ref: get_field_family(ref, custom_mart_of))
    fam_rt = ready_through_by_family(build)

    keys = {
        aid: {
            "pasteurize": resolved[aid].pasteurize,
            "universe": u_specs[aid].name,
            "nan_handling": resolved[aid].nan_handling,
        }
        for aid in artifacts
    }
    partitioned = partition_pool(keys)
    refs: dict[str, pl.DataFrame] = {}

    for pk, group_alphas in partitioned.items():
        first_aid = next(iter(group_alphas))
        u_spec = u_specs[first_aid]
        s = resolved[first_aid]

        fields_needed_set = set()
        for aid in group_alphas:
            art_fields = artifacts[aid].get("dependencies", {}).get("fields", [])
            fields_needed_set |= set(
                compute_fields_needed(
                    art_fields,
                    resolved[aid].neutralization,
                    execution_price="vwap",
                )
            )
        fields_needed = sorted(fields_needed_set)

        grid, membership_shifted = prepare_night_grid(
            night,
            build,
            loader,
            fields_needed,
            u_spec,
            pasteurize_on=(s.pasteurize == "on"),
            delay=s.delay,
            specs=specs,
            max_delay=max_delay,
        )

        evaluated = evaluate_dag_asof(dag_dict, grid, merged_basis)

        for k, out_nid in merged.outputs.items():
            if out_nid in evaluated.columns and k not in evaluated.columns:
                evaluated = evaluated.with_columns(pl.col(out_nid).alias(k))

        for aid in group_alphas:
            out_nid = merged.outputs.get(f"{aid}.final", merged.outputs.get(aid))
            fam_final = fam_map.get(out_nid, frozenset({"price", "universe"}))
            alpha_settings = resolved[aid]

            if alpha_ready(fam_final, alpha_settings.neutralization, fam_rt, night.session_d):
                group_col = GROUP_COL_BY_NEUTRALIZATION.get(alpha_settings.neutralization)
                frame_out = evaluated
                final_col = f"{aid}.final"
                if final_col not in frame_out.columns:
                    if out_nid in frame_out.columns:
                        frame_out = frame_out.with_columns(pl.col(out_nid).alias(final_col))
                    elif str(aid) in frame_out.columns:
                        frame_out = frame_out.with_columns(pl.col(str(aid)).alias(final_col))
                    else:
                        raise KeyError(f"Cột đầu ra {final_col} hoặc {out_nid} không có trong evaluated")

                if u_spec.mask_column in frame_out.columns:
                    frame_out = frame_out.drop(u_spec.mask_column)

                if alpha_settings.decay > 1:
                    frame_out = neutralize_before_decay(
                        frame_out,
                        membership_shifted,
                        [final_col],
                        mask_col=u_spec.mask_column,
                        neutralization=alpha_settings.neutralization,
                        group_col=group_col,
                    )

                frame_out = decay_signal(frame_out, [final_col], alpha_settings.decay)
                frame_out = restrict_to_universe(frame_out, membership_shifted, [final_col], mask_col=u_spec.mask_column)

                class _DummyConn:
                    async def fetch(self, *args, **kwargs): return []
                    async def fetchrow(self, *args, **kwargs): return None
                    async def fetchval(self, *args, **kwargs): return None
                    async def execute(self, *args, **kwargs): return None

                dummy_conn = _DummyConn()
                all_symbols = frame_out[ENTITY_KEY].unique().to_list() if ENTITY_KEY in frame_out.columns else SYMBOLS
                returns_today = {s: 0.0 for s in all_symbols}

                def _call_finish():
                    return _finish_one_alpha(
                        dummy_conn,
                        str(aid),
                        night.session_d,
                        frame_out,
                        alpha_settings,
                        returns_today,
                        u_spec=u_spec,
                        target_day=night.target,
                        is_first_night=True,
                    )

                try:
                    asyncio.get_running_loop()
                    with concurrent.futures.ThreadPoolExecutor(1) as executor:
                        finish_res = executor.submit(lambda: asyncio.run(_call_finish())).result()
                except RuntimeError:
                    finish_res = asyncio.run(_call_finish())

                _, _, _, _, target_weights, _ = finish_res
                ref_df = (
                    pl.DataFrame({
                        "date": [night.target] * len(target_weights),
                        ENTITY_KEY: list(target_weights.keys()),
                        "w": list(target_weights.values()),
                    })
                    .sort(["date", ENTITY_KEY])
                )
                refs[aid] = ref_df

    return refs


def _compute_multi_batch_budget(
    alphas: dict[str, Any], frame: pl.DataFrame, night: Night | None = None
) -> float:
    from alpha_dsl import DAG, merge_dags
    from app.pool.batch_plan import est_subgraph_ram_gb
    from app.pool.night import (
        _compute_specs_and_max_delay,
        _merge_basis,
        _resolve_alphas,
        output_tail_rows,
        tail_rows_needed,
    )
    from app.pool.session import get_calendar
    from app.pool.window import pool_window, resolve_window
    from app.services.fields_needed import GROUP_COL_BY_NEUTRALIZATION, fields_needed as compute_fields_needed

    resolved, u_specs, artifacts = _resolve_alphas(alphas)
    dags = {aid: DAG.from_dict(art["dag"]) for aid, art in artifacts.items()}
    merged = merge_dags(dags)
    merged_basis = _merge_basis(artifacts)
    mdag = merged.to_dict()

    specs, max_delay = _compute_specs_and_max_delay(artifacts, resolved)
    cal = get_calendar()
    w = pool_window(specs) + max_delay
    target_d = getattr(night, "session_d", D) if night is not None else D
    try:
        sessions = [d for d in cal._sessions_list if d <= target_d]
        start_d, _ = resolve_window(sessions, target_d, w)
        n_days = len([d for d in sessions if start_d <= d <= target_d]) + 1
    except Exception:
        n_days = w + 1

    cells = 1000
    n_symbols = max(1, cells // n_days)
    if isinstance(frame, pl.DataFrame) and frame.height > 0:
        n_symbols = (
            frame[ENTITY_KEY].n_unique()
            if ENTITY_KEY in frame.columns
            else frame.height
        )
        cells = max(1, n_days * n_symbols)

    all_fields_needed = set()
    for aid, art in artifacts.items():
        art_fields = art.get("dependencies", {}).get("fields", [])
        all_fields_needed |= set(
            compute_fields_needed(
                art_fields,
                resolved[aid].neutralization,
                execution_price="vwap",
            )
        )
    grid_cols = len(all_fields_needed) + 5

    output_tail = {}
    for aid in artifacts:
        out_nid = merged.outputs.get(f"{aid}.final", merged.outputs.get(str(aid)))
        if out_nid:
            output_tail[str(out_nid)] = output_tail_rows(resolved[aid])
    all_tail = tail_rows_needed(mdag, merged_basis, output_tail, n_days)

    from alpha_engine.asof_evaluator import cut_safe, prune_dag
    safe_nodes = cut_safe(mdag, merged_basis)
    single_ests = []
    for aid in alphas:
        out_node_id = str(merged.outputs.get(f"{aid}.final", merged.outputs.get(str(aid))))
        sub_dag = prune_dag(mdag, targets=[out_node_id], precomputed=[])
        sub_safe = {str(n["id"]) for n in sub_dag.get("nodes", []) if str(n["id"]) in safe_nodes}
        single_ests.append(
            est_subgraph_ram_gb(
                mdag,
                [out_node_id],
                keep_extra=sub_safe,
                cells=cells,
                grid_cols=grid_cols,
                basis=merged_basis,
                n_symbols=n_symbols,
                days=n_days,
                stack_tail=all_tail,
            )
        )
    max_single = max(single_ests)
    budget = max_single * 1.05
    all_outputs = [
        str(merged.outputs.get(f"{aid}.final", merged.outputs.get(str(aid))))
        for aid in alphas
    ]
    pool_est = est_subgraph_ram_gb(
        mdag,
        all_outputs,
        cells=cells,
        grid_cols=grid_cols,
        basis=merged_basis,
        n_symbols=n_symbols,
        days=n_days,
        stack_tail=all_tail,
    )
    assert budget < pool_est, f"Budget {budget:.8f} must be < pool_est {pool_est:.8f}"
    return budget


def test_invariant_b1_to_b5(fake_night, fake_frame, fake_alphas, tmp_path):
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)
    budget = _compute_multi_batch_budget(fake_alphas, fake_frame, fake_night)

    b1 = BuildRow(
        data_build_id="b1",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={
            "curated.curated_fields_price_daily": 101,
            "curated.curated_universe_membership": 102,
            "curated.curated_fields_group_daily": 103,
            "curated.curated_fields_vwap_daily": 104,
            "curated.curated_fields_fundamental_daily": 105,
            "curated.curated_macro_daily": 106,
            "curated.curated_dim_date": 100,
        },
        ready_through={
            "curated.curated_fields_price_daily": D,
            "curated.curated_universe_membership": D,
            "curated.curated_fields_group_daily": D,
            "curated.curated_fields_vwap_daily": D_PREV,
            "curated.curated_fields_fundamental_daily": D_PREV,
            "curated.curated_macro_daily": D_PREV,
            "curated.curated_dim_date": D,
        },
        endpoint_watermark={},
    )
    res_a1 = phase_a(night=fake_night, build=b1, alphas=fake_alphas, loader=fake_frame, cache=cache, ram_gb=budget, run_no=1)
    assert len(res_a1.batches) >= 2
    b_list1 = list(res_a1.batches)
    random.shuffle(b_list1)
    for b in b_list1:
        run_batch(night=fake_night, build=b1, alphas=fake_alphas, batch=b, loader=fake_frame, cache=cache, run_no=1)
    c1 = phase_c_partial(night=fake_night, run_no=1, batches=res_a1.batches, cache=cache)
    assert sorted(c1.keys()) == ["1", "5", "6", "7", "8"]

    b2 = BuildRow(
        data_build_id="b2",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids=dict(b1.snapshot_ids),
        ready_through={**b1.ready_through, "curated.curated_fields_vwap_daily": D},
        endpoint_watermark={},
    )
    res_a2 = phase_a(night=fake_night, build=b2, alphas=fake_alphas, loader=fake_frame, cache=cache, ram_gb=budget, run_no=2)
    assert len(res_a2.batches) >= 2
    b_list2 = list(res_a2.batches)
    random.shuffle(b_list2)
    for b in b_list2:
        run_batch(night=fake_night, build=b2, alphas=fake_alphas, batch=b, loader=fake_frame, cache=cache, run_no=2)
    c2 = phase_c_partial(night=fake_night, run_no=2, batches=res_a2.batches, cache=cache)
    assert sorted(c2.keys()) == ["1", "4", "5", "6", "7", "8"]

    b3 = BuildRow(
        data_build_id="b3",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids=dict(b1.snapshot_ids),
        ready_through={**b2.ready_through, "curated.curated_fields_fundamental_daily": D},
        endpoint_watermark={},
    )
    res_a3 = phase_a(night=fake_night, build=b3, alphas=fake_alphas, loader=fake_frame, cache=cache, ram_gb=budget, run_no=3)
    assert len(res_a3.batches) >= 2
    b_list3 = list(res_a3.batches)
    random.shuffle(b_list3)
    for b in b_list3:
        run_batch(night=fake_night, build=b3, alphas=fake_alphas, batch=b, loader=fake_frame, cache=cache, run_no=3)
    c3 = phase_c_partial(night=fake_night, run_no=3, batches=res_a3.batches, cache=cache)
    assert sorted(c3.keys()) == ["1", "2", "4", "5", "6", "7", "8"]

    b4 = BuildRow(
        data_build_id="b4",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={**b3.snapshot_ids, "curated.curated_fields_price_daily": 201},
        ready_through=dict(b3.ready_through),
        endpoint_watermark={},
    )
    res_a4 = phase_a(night=fake_night, build=b4, alphas=fake_alphas, loader=fake_frame, cache=cache, ram_gb=budget, run_no=4)
    assert len(res_a4.batches) >= 2
    b_list4 = list(res_a4.batches)
    random.shuffle(b_list4)
    for b in b_list4:
        run_batch(night=fake_night, build=b4, alphas=fake_alphas, batch=b, loader=fake_frame, cache=cache, run_no=4)
    c4 = phase_c_partial(night=fake_night, run_no=4, batches=res_a4.batches, cache=cache)
    assert sorted(c4.keys()) == ["1", "2", "4", "5", "6", "7", "8"]

    b5 = BuildRow(
        data_build_id="b5",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids=dict(b4.snapshot_ids),
        ready_through={**b4.ready_through, "curated.curated_macro_daily": D},
        endpoint_watermark={},
    )
    res_a5 = phase_a(night=fake_night, build=b5, alphas=fake_alphas, loader=fake_frame, cache=cache, ram_gb=budget, run_no=5)
    assert len(res_a5.batches) >= 2
    b_list5 = list(res_a5.batches)
    random.shuffle(b_list5)
    for b in b_list5:
        run_batch(night=fake_night, build=b5, alphas=fake_alphas, batch=b, loader=fake_frame, cache=cache, run_no=5)
    c5 = phase_c_partial(night=fake_night, run_no=5, batches=res_a5.batches, cache=cache)
    assert sorted(c5.keys()) == ["1", "2", "3", "4", "5", "6", "7", "8"]

    refs = reference_positions(night=fake_night, build=b5, alphas=fake_alphas, loader=fake_frame)
    assert len(refs) == 8

    for aid in fake_alphas:
        df_batch = c5[str(aid)].sort(["date", ENTITY_KEY])
        df_ref = refs[str(aid)].sort(["date", ENTITY_KEY])
        assert df_batch.equals(df_ref, null_equal=True), f"Lệch vị thế alpha {aid} trên B5 giữa batch và reference!"


def test_one_batch_equals_many_batches(fake_night, fake_frame, fake_alphas, tmp_path):
    b5 = BuildRow(
        data_build_id="b5",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={
            "curated.curated_fields_price_daily": 101,
            "curated.curated_universe_membership": 102,
            "curated.curated_fields_group_daily": 103,
            "curated.curated_fields_vwap_daily": 104,
            "curated.curated_fields_fundamental_daily": 105,
            "curated.curated_macro_daily": 106,
            "curated.curated_dim_date": 100,
        },
        ready_through={
            "curated.curated_fields_price_daily": D,
            "curated.curated_universe_membership": D,
            "curated.curated_fields_group_daily": D,
            "curated.curated_fields_vwap_daily": D,
            "curated.curated_fields_fundamental_daily": D,
            "curated.curated_macro_daily": D,
            "curated.curated_dim_date": D,
        },
        endpoint_watermark={},
    )

    cache_one = NightCache(pafs.LocalFileSystem(), str(tmp_path / "one"), D)
    res_a_one = phase_a(night=fake_night, build=b5, alphas=fake_alphas, loader=fake_frame, cache=cache_one, ram_gb=100.0, run_no=1)
    assert len(res_a_one.batches) == 1
    run_batch(night=fake_night, build=b5, alphas=fake_alphas, batch=res_a_one.batches[0], loader=fake_frame, cache=cache_one, run_no=1)
    drafts_one = phase_c_partial(night=fake_night, run_no=1, batches=res_a_one.batches, cache=cache_one)

    cache_many = NightCache(pafs.LocalFileSystem(), str(tmp_path / "many"), D)
    budget = _compute_multi_batch_budget(fake_alphas, fake_frame, fake_night)
    res_a_many = phase_a(night=fake_night, build=b5, alphas=fake_alphas, loader=fake_frame, cache=cache_many, ram_gb=budget, run_no=2)
    assert len(res_a_many.batches) >= 2
    for b in res_a_many.batches:
        run_batch(night=fake_night, build=b5, alphas=fake_alphas, batch=b, loader=fake_frame, cache=cache_many, run_no=2)
    drafts_many = phase_c_partial(night=fake_night, run_no=2, batches=res_a_many.batches, cache=cache_many)

    for aid in fake_alphas:
        d1 = drafts_one[str(aid)].sort(["date", ENTITY_KEY])
        d2 = drafts_many[str(aid)].sort(["date", ENTITY_KEY])
        assert d1.equals(d2, null_equal=True), f"Lệch vị thế giữa 1 lô và nhiều lô cho alpha {aid}"


def test_node_not_recomputed_when_only_macro_changes(fake_night, fake_frame, fake_alphas, tmp_path):
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)

    b4 = BuildRow(
        data_build_id="b4",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={
            "curated.curated_fields_price_daily": 201,
            "curated.curated_universe_membership": 102,
            "curated.curated_fields_group_daily": 103,
            "curated.curated_fields_vwap_daily": 104,
            "curated.curated_fields_fundamental_daily": 105,
            "curated.curated_macro_daily": 106,
            "curated.curated_dim_date": 100,
        },
        ready_through={
            "curated.curated_fields_price_daily": D,
            "curated.curated_universe_membership": D,
            "curated.curated_fields_group_daily": D,
            "curated.curated_fields_vwap_daily": D,
            "curated.curated_fields_fundamental_daily": D,
            "curated.curated_macro_daily": D_PREV,
            "curated.curated_dim_date": D,
        },
        endpoint_watermark={},
    )
    budget = _compute_multi_batch_budget(fake_alphas, fake_frame, fake_night)
    res_a4 = phase_a(night=fake_night, build=b4, alphas=fake_alphas, loader=fake_frame, cache=cache, ram_gb=budget, run_no=1)
    assert len(res_a4.batches) >= 2
    for b in res_a4.batches:
        run_batch(night=fake_night, build=b4, alphas=fake_alphas, batch=b, loader=fake_frame, cache=cache, run_no=1)

    b5 = BuildRow(
        data_build_id="b5",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids=dict(b4.snapshot_ids),
        ready_through={**b4.ready_through, "curated.curated_macro_daily": D},
        endpoint_watermark={},
    )
    res_a5 = phase_a(night=fake_night, build=b5, alphas=fake_alphas, loader=fake_frame, cache=cache, ram_gb=budget, run_no=2)
    assert len(res_a5.batches) >= 2

    batch_alpha_3 = None
    for b in res_a5.batches:
        res_b = run_batch(night=fake_night, build=b5, alphas=fake_alphas, batch=b, loader=fake_frame, cache=cache, run_no=2)
        if 3 in b.alpha_ids:
            batch_alpha_3 = res_b
        if 1 in b.alpha_ids and 3 not in b.alpha_ids:
            assert len(res_b.computed) <= 3

    assert batch_alpha_3 is not None
    assert "3" in batch_alpha_3.drafts


def test_b4_invalidates_everything(fake_night, fake_frame, fake_alphas, tmp_path):
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)

    b3 = BuildRow(
        data_build_id="b3",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={
            "curated.curated_fields_price_daily": 101,
            "curated.curated_universe_membership": 102,
            "curated.curated_fields_group_daily": 103,
            "curated.curated_fields_vwap_daily": 104,
            "curated.curated_fields_fundamental_daily": 105,
            "curated.curated_macro_daily": 106,
            "curated.curated_dim_date": 100,
        },
        ready_through={
            "curated.curated_fields_price_daily": D,
            "curated.curated_universe_membership": D,
            "curated.curated_fields_group_daily": D,
            "curated.curated_fields_vwap_daily": D,
            "curated.curated_fields_fundamental_daily": D,
            "curated.curated_macro_daily": D_PREV,
            "curated.curated_dim_date": D,
        },
        endpoint_watermark={},
    )
    budget = _compute_multi_batch_budget(fake_alphas, fake_frame, fake_night)
    res_a3 = phase_a(night=fake_night, build=b3, alphas=fake_alphas, loader=fake_frame, cache=cache, ram_gb=budget, run_no=1)
    assert len(res_a3.batches) >= 2
    for b in res_a3.batches:
        run_batch(night=fake_night, build=b3, alphas=fake_alphas, batch=b, loader=fake_frame, cache=cache, run_no=1)

    b4 = BuildRow(
        data_build_id="b4",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={**b3.snapshot_ids, "curated.curated_fields_price_daily": 201},
        ready_through=dict(b3.ready_through),
        endpoint_watermark={},
    )
    res_a4 = phase_a(night=fake_night, build=b4, alphas=fake_alphas, loader=fake_frame, cache=cache, ram_gb=budget, run_no=2)
    assert len(res_a4.batches) >= 2

    total_computed_b4 = 0
    for b in res_a4.batches:
        res_b = run_batch(night=fake_night, build=b4, alphas=fake_alphas, batch=b, loader=fake_frame, cache=cache, run_no=2)
        total_computed_b4 += len(res_b.computed)

    assert total_computed_b4 > 0
    c4 = phase_c_partial(night=fake_night, run_no=2, batches=res_a4.batches, cache=cache)
    assert sorted(c4.keys()) == ["1", "2", "4", "5", "6", "7", "8"]


def test_phase_a_recomputes_node_when_cached_for_only_one_partition(fake_night, fake_frame, fake_alphas, tmp_path):
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)

    b5 = BuildRow(
        data_build_id="b5",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={
            "curated.curated_fields_price_daily": 101,
            "curated.curated_universe_membership": 102,
            "curated.curated_fields_group_daily": 103,
            "curated.curated_fields_vwap_daily": 104,
            "curated.curated_fields_fundamental_daily": 105,
            "curated.curated_macro_daily": 106,
            "curated.curated_dim_date": 100,
        },
        ready_through={
            "curated.curated_fields_price_daily": D,
            "curated.curated_universe_membership": D,
            "curated.curated_fields_group_daily": D,
            "curated.curated_fields_vwap_daily": D,
            "curated.curated_fields_fundamental_daily": D,
            "curated.curated_macro_daily": D,
            "curated.curated_dim_date": D,
        },
        endpoint_watermark={},
    )

    two_alphas = {
        "7": fake_alphas["7"],
        "8": fake_alphas["8"],
    }

    res_a1 = phase_a(
        night=fake_night,
        build=b5,
        alphas={"7": fake_alphas["7"]},
        loader=fake_frame,
        cache=cache,
        run_no=1,
    )
    for b in res_a1.batches:
        run_batch(
            night=fake_night,
            build=b5,
            alphas={"7": fake_alphas["7"]},
            batch=b,
            loader=fake_frame,
            cache=cache,
            run_no=1,
        )

    dag7 = fake_alphas["7"]["artifact"]["dag"]
    rank_nid = next(str(n["id"]) for n in dag7["nodes"] if n.get("kind") == "call")
    fam_map = fam_of_nodes(dag7, lambda ref: get_field_family(ref))
    window = (fake_night.session_d.isoformat(), fake_night.target.isoformat())
    node_fam = fam_map[rank_nid]

    ck_3000 = node_cache_key(fake_night, ("off", "TOP3000", "off"), 1, rank_nid, window, node_fam, b5, tail_rows=1)
    ck_500 = node_cache_key(fake_night, ("off", "TOP500", "off"), 1, rank_nid, window, node_fam, b5, tail_rows=1)

    assert cache.exists(ck_3000), "Khoá TOP3000 phải có trong cache sau lượt 1"
    assert not cache.exists(ck_500), "Khoá TOP500 chưa được tính và không được có trong cache trước lượt 2"

    res_a2 = phase_a(
        night=fake_night,
        build=b5,
        alphas=two_alphas,
        loader=fake_frame,
        cache=cache,
        run_no=2,
    )
    for b in res_a2.batches:
        run_batch(
            night=fake_night,
            build=b5,
            alphas=two_alphas,
            batch=b,
            loader=fake_frame,
            cache=cache,
            run_no=2,
        )

    assert cache.exists(ck_3000), "Khoá TOP3000 phải tồn tại trong cache"
    assert cache.exists(ck_500), "Khoá TOP500 phải được tính và ghi vào cache"

    drafts = phase_c_partial(night=fake_night, run_no=2, batches=res_a2.batches, cache=cache)
    refs = reference_positions(night=fake_night, build=b5, alphas=two_alphas, loader=fake_frame)

    for aid in two_alphas:
        df_batch = drafts[str(aid)].sort(["date", ENTITY_KEY])
        df_ref = refs[str(aid)].sort(["date", ENTITY_KEY])
        assert df_batch.equals(df_ref, null_equal=True), f"Lệch vị thế alpha {aid} giữa batch và reference!"


def test_phase_a_cells_matches_real_grid_on_fake_frame(fake_night, fake_frame, fake_alphas, tmp_path):
    b = BuildRow(
        data_build_id="b_test",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={},
        ready_through={
            "curated.curated_fields_price_daily": D,
            "curated.curated_universe_membership": D,
            "curated.curated_fields_group_daily": D,
            "curated.curated_dim_date": D,
        },
        endpoint_watermark={},
    )
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)
    res_a = phase_a(night=fake_night, build=b, alphas=fake_alphas, loader=fake_frame, cache=cache, ram_gb=100.0)

    assert res_a.cells == 50
    assert res_a.cells > 5

    resolved, u_specs, artifacts = _resolve_alphas(fake_alphas)
    specs, max_delay = _compute_specs_and_max_delay(artifacts, resolved)
    grid, _ = prepare_night_grid(
        fake_night, b, fake_frame, ["close"], u_specs["1"], False, 1, specs=specs, max_delay=max_delay
    )
    assert res_a.cells == grid.height


def test_prepare_night_grid_loader_called_with_window_start_not_1990(fake_night, fake_frame, fake_alphas):
    called_starts = []

    def mock_loader(fields, start, end, **kwargs):
        called_starts.append(start)
        return fake_frame.filter((pl.col("date") >= start) & (pl.col("date") <= end)), None

    resolved, u_specs, artifacts = _resolve_alphas(fake_alphas)
    specs, max_delay = _compute_specs_and_max_delay(artifacts, resolved)
    b = BuildRow(
        data_build_id="b_test",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={},
        ready_through={"curated.curated_fields_price_daily": D},
        endpoint_watermark={},
    )

    prepare_night_grid(
        fake_night, b, mock_loader, ["close"], u_specs["1"], False, 1, specs=specs, max_delay=max_delay
    )

    assert len(called_starts) == 1
    start_called = called_starts[0]
    assert start_called != dt.date(1990, 1, 1)
    assert start_called >= dt.date(2026, 10, 8)


def test_prepare_night_grid_specs_none_raises(fake_night, fake_frame, fake_alphas):
    resolved, u_specs, _ = _resolve_alphas(fake_alphas)
    b = BuildRow(
        data_build_id="b_test",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={},
        ready_through={"curated.curated_fields_price_daily": D},
        endpoint_watermark={},
    )
    with pytest.raises(ValueError, match="specs is required"):
        prepare_night_grid(
            fake_night, b, fake_frame, ["close"], u_specs["1"], False, 1, specs=None
        )

    with pytest.raises(ValueError, match="specs is required"):
        prepare_night_grid(
            fake_night, b, fake_frame, ["close"], u_specs["1"], False, 1
        )


def test_night_vs_run_pool_universe_neutralization_no_nulls(fake_night, fake_frame, tmp_path):
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)

    test_alphas = {
        "8": {
            "artifact": compile_alpha("rank(close)", "8", field_catalog=CATALOG).to_dict(),
            "settings": {"neutralization": "none", "decay": 1, "pasteurize": "off", "universe": "TOP500"},
        },
        "5": {
            "artifact": compile_alpha("rank(close)", "5", field_catalog=CATALOG).to_dict(),
            "settings": {"neutralization": "sector", "decay": 2, "pasteurize": "off", "universe": "TOP3000"},
        },
        "9": {
            "artifact": compile_alpha("close / net_income", "9", field_catalog=CATALOG).to_dict(),
            "settings": {"neutralization": "industry", "decay": 1, "pasteurize": "off", "universe": "TOP500"},
        },
    }

    b5 = BuildRow(
        data_build_id="b5_test",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={
            "curated.curated_fields_price_daily": 101,
            "curated.curated_universe_membership": 102,
            "curated.curated_fields_group_daily": 103,
            "curated.curated_fields_vwap_daily": 104,
            "curated.curated_fields_fundamental_daily": 105,
            "curated.curated_macro_daily": 106,
            "curated.curated_dim_date": 100,
        },
        ready_through={
            "curated.curated_fields_price_daily": D,
            "curated.curated_universe_membership": D,
            "curated.curated_fields_group_daily": D,
            "curated.curated_fields_vwap_daily": D,
            "curated.curated_fields_fundamental_daily": D,
            "curated.curated_macro_daily": D,
            "curated.curated_dim_date": D,
        },
        endpoint_watermark={},
    )

    res_a = phase_a(night=fake_night, build=b5, alphas=test_alphas, loader=fake_frame, cache=cache, ram_gb=2.0, run_no=1)
    for b in res_a.batches:
        run_batch(night=fake_night, build=b5, alphas=test_alphas, batch=b, loader=fake_frame, cache=cache, run_no=1)
    night_drafts = phase_c_partial(night=fake_night, run_no=1, batches=res_a.batches, cache=cache)

    refs = reference_positions(night=fake_night, build=b5, alphas=test_alphas, loader=fake_frame)

    assert set(night_drafts.keys()) == {"5", "8", "9"}
    assert set(refs.keys()) == {"5", "8", "9"}

    for aid in test_alphas:
        d_night = night_drafts[aid].sort(["date", ENTITY_KEY])
        d_ref = refs[aid].sort(["date", ENTITY_KEY])

        assert d_night["w"].is_null().sum() == 0, f"Alpha {aid} đường đêm chứa null!"
        assert d_night["w"].is_nan().sum() == 0, f"Alpha {aid} đường đêm chứa NaN!"
        assert d_ref["w"].is_null().sum() == 0, f"Alpha {aid} runner chứa null!"
        assert d_ref["w"].is_nan().sum() == 0, f"Alpha {aid} runner chứa NaN!"

        assert d_night.equals(d_ref, null_equal=True), f"Lệch vị thế alpha {aid} giữa đường đêm và runner!"

    for aid in ["8", "9"]:
        symbols = set(night_drafts[aid][ENTITY_KEY].to_list())
        assert symbols == {"AAPL", "MSFT", "GOOG"}, f"Alpha {aid} TOP500 chứa mã ngoài rổ: {symbols}"
        assert "AMZN" not in symbols
        assert "META" not in symbols

    assert set(night_drafts["5"][ENTITY_KEY].to_list()) == {"AAPL", "MSFT", "GOOG", "AMZN", "META"}


def test_prepare_night_grid_raises_when_catalog_errors(fake_night, fake_frame, fake_alphas):
    from unittest.mock import MagicMock

    resolved, u_specs, artifacts = _resolve_alphas(fake_alphas)
    specs, max_delay = _compute_specs_and_max_delay(artifacts, resolved)
    b = BuildRow(
        data_build_id="b_test",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={"curated.curated_universe_membership": 1234},
        ready_through={"curated.curated_fields_price_daily": D, "curated.curated_universe_membership": D},
        endpoint_watermark={},
    )
    frame_no_u = fake_frame.drop(["in_top3000", "in_top500"])

    failing_catalog = MagicMock()
    failing_catalog.load_table.side_effect = RuntimeError("Catalog network error / PyIceberg connection failed")

    with pytest.raises(RuntimeError, match="Catalog network error"):
        prepare_night_grid(
            fake_night,
            b,
            frame_no_u,
            ["close"],
            u_specs["1"],
            False,
            1,
            specs=specs,
            max_delay=max_delay,
            catalog=failing_catalog,
        )


def test_run_batch_raises_when_catalog_errors(fake_night, fake_frame, fake_alphas, tmp_path):
    from unittest.mock import MagicMock
    from app.pool.batch_plan import BatchPlan

    frame_no_u = fake_frame.drop(["in_top3000", "in_top500"])

    b = BuildRow(
        data_build_id="b_test",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={"curated.curated_universe_membership": 1234},
        ready_through={"curated.curated_fields_price_daily": D, "curated.curated_universe_membership": D},
        endpoint_watermark={},
    )
    failing_catalog = MagicMock()
    failing_catalog.load_table.side_effect = ConnectionError("Iceberg catalog down")

    fs = pafs.LocalFileSystem()
    cache = NightCache(fs=fs, prefix=str(tmp_path / "cache"), night_d=fake_night.session_d)
    batch = BatchPlan(batch_no=1, alpha_ids=["1"], node_ids=["1.rank"], est_ram_gb=0.1)

    with pytest.raises(ConnectionError, match="Iceberg catalog down"):
        run_batch(
            night=fake_night,
            build=b,
            alphas=fake_alphas,
            batch=batch,
            loader=frame_no_u,
            cache=cache,
            run_no=1,
            catalog=failing_catalog,
        )

    assert cache.get_frame("draft/1/1") is None


def test_invariant_shared_gen_mixed_decay(fake_night, fake_frame, fake_alphas, tmp_path, monkeypatch):
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)
    mixed_alphas = dict(fake_alphas)
    mixed_alphas["11"] = {
        "artifact": compile_alpha("ts_sum(close > 5, 4)", "11", field_catalog=CATALOG).to_dict(),
        "settings": {"neutralization": "none", "decay": 1, "pasteurize": "off", "universe": "TOP3000"},
    }
    mixed_alphas["12"] = {
        "artifact": compile_alpha("ts_sum(close > 5, 4)", "12", field_catalog=CATALOG).to_dict(),
        "settings": {"neutralization": "none", "decay": 5, "pasteurize": "off", "universe": "TOP3000"},
    }
    for i in range(1, 10):
        mixed_alphas[f"10{i}"] = {
            "artifact": compile_alpha(f"ts_sum(close > 5, 4) + rank(close + {i})", f"10{i}", field_catalog=CATALOG).to_dict(),
            "settings": {"neutralization": "none", "decay": 1, "pasteurize": "off", "universe": "TOP3000"},
        }
    for i in range(1, 10):
        mixed_alphas[f"20{i}"] = {
            "artifact": compile_alpha(f"rank(volume + {i}) + rank(high + {i})", f"20{i}", field_catalog=CATALOG).to_dict(),
            "settings": {"neutralization": "none", "decay": 1, "pasteurize": "off", "universe": "TOP3000"},
        }
    b5 = BuildRow(
        data_build_id="b5_mixed",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={
            "curated.curated_fields_price_daily": 101,
            "curated.curated_universe_membership": 102,
            "curated.curated_fields_group_daily": 103,
            "curated.curated_fields_vwap_daily": 104,
            "curated.curated_fields_fundamental_daily": 105,
            "curated.curated_macro_daily": 106,
            "curated.curated_dim_date": 100,
        },
        ready_through={
            "curated.curated_fields_price_daily": D,
            "curated.curated_universe_membership": D,
            "curated.curated_fields_group_daily": D,
            "curated.curated_fields_vwap_daily": D,
            "curated.curated_fields_fundamental_daily": D,
            "curated.curated_macro_daily": D,
            "curated.curated_dim_date": D,
        },
        endpoint_watermark={},
    )
    budget = _compute_multi_batch_budget(mixed_alphas, fake_frame, fake_night)

    import app.pool.night as night_mod
    orig_eval = night_mod.evaluate_dag_asof_partial
    phase_a_eval_calls = 0

    def wrapped_eval(*args, **kwargs):
        nonlocal phase_a_eval_calls
        phase_a_eval_calls += 1
        return orig_eval(*args, **kwargs)

    monkeypatch.setattr(night_mod, "evaluate_dag_asof_partial", wrapped_eval)
    res_a = phase_a(night=fake_night, build=b5, alphas=mixed_alphas, loader=fake_frame, cache=cache, ram_gb=budget, run_no=1)
    monkeypatch.setattr(night_mod, "evaluate_dag_asof_partial", orig_eval)

    assert len(res_a.batches) >= 2
    ts_sum_art = compile_alpha("ts_sum(close > 5, 4)", "probe", field_catalog=CATALOG).to_dict()
    ts_sum_out = ts_sum_art["dag"]["outputs"]["probe.final"]
    assert ts_sum_out in res_a.shared_nodes
    assert phase_a_eval_calls == 1

    b_list = list(res_a.batches)
    random.shuffle(b_list)
    for b in b_list:
        run_batch(night=fake_night, build=b5, alphas=mixed_alphas, batch=b, loader=fake_frame, cache=cache, run_no=1)
    drafts = phase_c_partial(night=fake_night, run_no=1, batches=res_a.batches, cache=cache)
    refs = reference_positions(night=fake_night, build=b5, alphas=mixed_alphas, loader=fake_frame)

    assert set(drafts.keys()) == set(mixed_alphas.keys())
    assert set(refs.keys()) == set(mixed_alphas.keys())
    for aid in mixed_alphas:
        d_night = drafts[str(aid)].sort(["date", ENTITY_KEY])
        d_ref = refs[str(aid)].sort(["date", ENTITY_KEY])
        assert d_night.equals(d_ref, null_equal=True), f"Alpha {aid} positions mismatch reference_positions"


def test_phase_a_evaluates_only_shared_ancestors(fake_night, fake_frame, fake_alphas, tmp_path, monkeypatch):
    from alpha_engine.asof_evaluator import prune_dag
    import app.pool.night as night_mod
    orig_eval = night_mod.evaluate_dag_asof_partial
    evaluated_node_counts = []
    evaluated_node_ids = set()

    def wrapped_eval(dag, *args, **kwargs):
        keep = kwargs.get("keep", ())
        precomputed = kwargs.get("precomputed", ())
        pruned = prune_dag(dag, targets=keep, precomputed=precomputed)
        nodes = pruned.get("nodes", [])
        evaluated_node_counts.append(len(nodes))
        evaluated_node_ids.update(n["id"] for n in nodes)
        return orig_eval(dag, *args, **kwargs)

    monkeypatch.setattr(night_mod, "evaluate_dag_asof_partial", wrapped_eval)

    test_alphas = {k: v for k, v in fake_alphas.items() if k != "8"}
    test_alphas["11"] = {
        "artifact": compile_alpha("ts_sum(close > 5, 4)", "11", field_catalog=CATALOG).to_dict(),
        "settings": {"neutralization": "none", "decay": 1, "pasteurize": "off", "universe": "TOP3000"},
    }
    test_alphas["12"] = {
        "artifact": compile_alpha("ts_sum(close > 5, 4)", "12", field_catalog=CATALOG).to_dict(),
        "settings": {"neutralization": "none", "decay": 5, "pasteurize": "off", "universe": "TOP3000"},
    }
    for i in range(1, 10):
        test_alphas[f"10{i}"] = {
            "artifact": compile_alpha(f"ts_sum(close > 5, 4) + rank(close + {i})", f"10{i}", field_catalog=CATALOG).to_dict(),
            "settings": {"neutralization": "none", "decay": 1, "pasteurize": "off", "universe": "TOP3000"},
        }

    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)
    b5 = BuildRow(
        data_build_id="b5_anc",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={
            "curated.curated_fields_price_daily": 101,
            "curated.curated_universe_membership": 102,
            "curated.curated_fields_group_daily": 103,
            "curated.curated_fields_vwap_daily": 104,
            "curated.curated_fields_fundamental_daily": 105,
            "curated.curated_macro_daily": 106,
            "curated.curated_dim_date": 100,
        },
        ready_through={
            "curated.curated_fields_price_daily": D,
            "curated.curated_universe_membership": D,
            "curated.curated_fields_group_daily": D,
            "curated.curated_fields_vwap_daily": D,
            "curated.curated_fields_fundamental_daily": D,
            "curated.curated_macro_daily": D,
            "curated.curated_dim_date": D,
        },
        endpoint_watermark={},
    )
    budget = _compute_multi_batch_budget(test_alphas, fake_frame, fake_night)
    res_a = phase_a(night=fake_night, build=b5, alphas=test_alphas, loader=fake_frame, cache=cache, ram_gb=budget, run_no=1)

    ts_sum_art = compile_alpha("ts_sum(close > 5, 4)", "probe", field_catalog=CATALOG).to_dict()
    ts_sum_out = ts_sum_art["dag"]["outputs"]["probe.final"]
    assert ts_sum_out in res_a.shared_nodes

    dags = {aid: DAG.from_dict(art["artifact"]["dag"]) for aid, art in test_alphas.items()}
    merged_pool = merge_dags(dags).to_dict()
    total_pool_nodes = len(merged_pool.get("nodes", []))

    by_id = {n["id"]: n for n in merged_pool.get("nodes", [])}
    shared_ancestors = set()
    stack = list(res_a.shared_nodes)
    while stack:
        curr = stack.pop()
        if curr in shared_ancestors or curr not in by_id:
            continue
        shared_ancestors.add(curr)
        for c in by_id[curr].get("children", []):
            stack.append(c)

    assert sum(evaluated_node_counts) <= len(shared_ancestors)
    assert sum(evaluated_node_counts) < total_pool_nodes


def test_phase_a_waves_same_result(fake_night, fake_frame, tmp_path, monkeypatch):
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)
    test_alphas = {}
    idx = 1
    for i in range(1, 7):
        test_alphas[str(idx)] = {'artifact': compile_alpha(f'rank(close + {i})', str(idx), field_catalog=CATALOG).to_dict(), 'settings': {'neutralization': 'none', 'decay': 1, 'pasteurize': 'off', 'universe': 'TOP3000'}}; idx += 1
        test_alphas[str(idx)] = {'artifact': compile_alpha(f'rank(close + {i}) + 1.0', str(idx), field_catalog=CATALOG).to_dict(), 'settings': {'neutralization': 'none', 'decay': 1, 'pasteurize': 'off', 'universe': 'TOP3000'}}; idx += 1
    for i in range(1, 6):
        test_alphas[str(idx)] = {'artifact': compile_alpha(f'rank(close + {i}) + rank(close + {i+1})', str(idx), field_catalog=CATALOG).to_dict(), 'settings': {'neutralization': 'none', 'decay': 1, 'pasteurize': 'off', 'universe': 'TOP3000'}}; idx += 1

    b5 = BuildRow(
        data_build_id="b5_waves",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={
            "curated.curated_fields_price_daily": 101,
            "curated.curated_universe_membership": 102,
            "curated.curated_fields_group_daily": 103,
            "curated.curated_fields_vwap_daily": 104,
            "curated.curated_fields_fundamental_daily": 105,
            "curated.curated_macro_daily": 106,
            "curated.curated_dim_date": 100,
        },
        ready_through={
            "curated.curated_fields_price_daily": D,
            "curated.curated_universe_membership": D,
            "curated.curated_fields_group_daily": D,
            "curated.curated_fields_vwap_daily": D,
            "curated.curated_fields_fundamental_daily": D,
            "curated.curated_macro_daily": D,
            "curated.curated_dim_date": D,
        },
        endpoint_watermark={},
    )
    budget = _compute_multi_batch_budget(test_alphas, fake_frame, fake_night)

    import app.pool.night as night_mod
    orig_eval = night_mod.evaluate_dag_asof_partial
    phase_a_eval_calls = 0

    def wrapped_eval(*args, **kwargs):
        nonlocal phase_a_eval_calls
        phase_a_eval_calls += 1
        return orig_eval(*args, **kwargs)

    monkeypatch.setattr(night_mod, "evaluate_dag_asof_partial", wrapped_eval)
    res_a = phase_a(night=fake_night, build=b5, alphas=test_alphas, loader=fake_frame, cache=cache, ram_gb=budget, run_no=1)
    monkeypatch.setattr(night_mod, "evaluate_dag_asof_partial", orig_eval)

    assert len(res_a.batches) >= 2
    assert len(res_a.shared_nodes) >= 2
    assert phase_a_eval_calls >= 2

    for b in res_a.batches:
        run_batch(night=fake_night, build=b5, alphas=test_alphas, batch=b, loader=fake_frame, cache=cache, run_no=1)
    drafts = phase_c_partial(night=fake_night, run_no=1, batches=res_a.batches, cache=cache)
    refs = reference_positions(night=fake_night, build=b5, alphas=test_alphas, loader=fake_frame)

    assert set(drafts.keys()) == set(test_alphas.keys())
    for aid in test_alphas:
        d_night = drafts[aid].sort(["date", ENTITY_KEY])
        d_ref = refs[aid].sort(["date", ENTITY_KEY])
        assert d_night.equals(d_ref, null_equal=True)


def test_phase_a_wave_loads_only_frontier(fake_night, fake_frame, tmp_path, monkeypatch):
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)
    test_alphas = {}
    idx = 1
    for i in range(1, 7):
        test_alphas[str(idx)] = {'artifact': compile_alpha(f'rank(close + {i})', str(idx), field_catalog=CATALOG).to_dict(), 'settings': {'neutralization': 'none', 'decay': 1, 'pasteurize': 'off', 'universe': 'TOP3000'}}; idx += 1
        test_alphas[str(idx)] = {'artifact': compile_alpha(f'rank(close + {i}) + 1.0', str(idx), field_catalog=CATALOG).to_dict(), 'settings': {'neutralization': 'none', 'decay': 1, 'pasteurize': 'off', 'universe': 'TOP3000'}}; idx += 1
    for i in range(1, 6):
        test_alphas[str(idx)] = {'artifact': compile_alpha(f'rank(close + {i}) + rank(close + {i+1})', str(idx), field_catalog=CATALOG).to_dict(), 'settings': {'neutralization': 'none', 'decay': 1, 'pasteurize': 'off', 'universe': 'TOP3000'}}; idx += 1

    test_alphas[str(idx)] = {'artifact': compile_alpha('(rank(close + 1) + rank(close + 2)) * 1.0', str(idx), field_catalog=CATALOG).to_dict(), 'settings': {'neutralization': 'none', 'decay': 1, 'pasteurize': 'off', 'universe': 'TOP3000'}}; idx += 1
    test_alphas[str(idx)] = {'artifact': compile_alpha('(rank(close + 1) + rank(close + 2)) * 2.0', str(idx), field_catalog=CATALOG).to_dict(), 'settings': {'neutralization': 'none', 'decay': 1, 'pasteurize': 'off', 'universe': 'TOP3000'}}; idx += 1

    b5 = BuildRow(
        data_build_id="b5_waves_frontier",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={
            "curated.curated_fields_price_daily": 101,
            "curated.curated_universe_membership": 102,
            "curated.curated_fields_group_daily": 103,
            "curated.curated_fields_vwap_daily": 104,
            "curated.curated_fields_fundamental_daily": 105,
            "curated.curated_macro_daily": 106,
            "curated.curated_dim_date": 100,
        },
        ready_through={
            "curated.curated_fields_price_daily": D,
            "curated.curated_universe_membership": D,
            "curated.curated_fields_group_daily": D,
            "curated.curated_fields_vwap_daily": D,
            "curated.curated_fields_fundamental_daily": D,
            "curated.curated_macro_daily": D,
            "curated.curated_dim_date": D,
        },
        endpoint_watermark={},
    )
    budget = _compute_multi_batch_budget(test_alphas, fake_frame, fake_night)

    import app.pool.night as night_mod
    orig_eval = night_mod.evaluate_dag_asof_partial
    wave_calls = []

    def wrapped_eval(dag, *args, **kwargs):
        precomp = kwargs.get("precomputed") or {}
        keep = kwargs.get("keep") or ()
        wave_calls.append({
            "dag": dag,
            "keep": set(keep),
            "precomputed_keys": set(precomp.keys()),
        })
        return orig_eval(dag, *args, **kwargs)

    monkeypatch.setattr(night_mod, "evaluate_dag_asof_partial", wrapped_eval)
    res_a = phase_a(night=fake_night, build=b5, alphas=test_alphas, loader=fake_frame, cache=cache, ram_gb=budget, run_no=1)
    monkeypatch.setattr(night_mod, "evaluate_dag_asof_partial", orig_eval)

    assert len(wave_calls) >= 2, f"Cần ít nhất 2 đợt, thực tế: {len(wave_calls)}"
    assert len(res_a.shared_nodes) >= 2

    from alpha_engine.asof_evaluator import prune_dag
    cum_shared = set()
    for i, w in enumerate(wave_calls):
        cached_in_dag = {nid for nid in cum_shared if nid not in w["keep"]}
        pruned = prune_dag(w["dag"], targets=w["keep"], precomputed=cached_in_dag)
        frontier = {str(n["id"]) for n in pruned.get("nodes", []) if str(n["id"]) in cached_in_dag}
        assert w["precomputed_keys"] <= frontier, (
            f"Wave {i+1}: precomputed {w['precomputed_keys']} không phải tập con của frontier {frontier}"
        )
        if i >= 1:
            assert len(w["precomputed_keys"]) < len(cum_shared), (
                f"Wave {i+1}: precomputed count {len(w['precomputed_keys'])} không nhỏ hơn cum_shared {len(cum_shared)}"
            )
        cum_shared.update(w["keep"])

    for b in res_a.batches:
        run_batch(night=fake_night, build=b5, alphas=test_alphas, batch=b, loader=fake_frame, cache=cache, run_no=1)
    drafts = phase_c_partial(night=fake_night, run_no=1, batches=res_a.batches, cache=cache)
    refs = reference_positions(night=fake_night, build=b5, alphas=test_alphas, loader=fake_frame)

    assert set(drafts.keys()) == set(test_alphas.keys())
    for aid in test_alphas:
        d_night = drafts[aid].sort(["date", ENTITY_KEY])
        d_ref = refs[aid].sort(["date", ENTITY_KEY])
        assert d_night.equals(d_ref, null_equal=True), f"Alpha {aid} positions mismatch reference_positions"


def test_invariant_unsplittable_cluster(fake_night, fake_frame, tmp_path):
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)
    gen_inner = "ts_sum(ts_delta(close, 1) > 0, 5)"
    arts = {}
    for i in range(8):
        w = 10 + i
        arts[f"{i+1}"] = compile_alpha(f"ts_mean({gen_inner}, {w})", f"{i+1}", field_catalog=CATALOG).to_dict()
    cluster_alphas = {
        f"{i+1}": {
            "artifact": arts[f"{i+1}"],
            "settings": {"neutralization": "none", "decay": 1, "pasteurize": "off", "universe": "TOP3000"},
        }
        for i in range(8)
    }
    b5 = BuildRow(
        data_build_id="b5_cluster",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={
            "curated.curated_fields_price_daily": 101,
            "curated.curated_universe_membership": 102,
            "curated.curated_fields_group_daily": 103,
            "curated.curated_fields_vwap_daily": 104,
            "curated.curated_fields_fundamental_daily": 105,
            "curated.curated_macro_daily": 106,
            "curated.curated_dim_date": 100,
        },
        ready_through={
            "curated.curated_fields_price_daily": D,
            "curated.curated_universe_membership": D,
            "curated.curated_fields_group_daily": D,
            "curated.curated_fields_vwap_daily": D,
            "curated.curated_fields_fundamental_daily": D,
            "curated.curated_macro_daily": D,
            "curated.curated_dim_date": D,
        },
        endpoint_watermark={},
    )
    res_a = phase_a(night=fake_night, build=b5, alphas=cluster_alphas, loader=fake_frame, cache=cache, ram_gb=0.00076, run_no=1)
    assert len(res_a.batches) >= 3
    for b in res_a.batches:
        run_batch(night=fake_night, build=b5, alphas=cluster_alphas, batch=b, loader=fake_frame, cache=cache, run_no=1)
    drafts = phase_c_partial(night=fake_night, run_no=1, batches=res_a.batches, cache=cache)
    refs = reference_positions(night=fake_night, build=b5, alphas=cluster_alphas, loader=fake_frame)

    assert set(drafts.keys()) == set(cluster_alphas.keys())
    for aid in cluster_alphas:
        d_night = drafts[aid].sort(["date", ENTITY_KEY])
        d_ref = refs[aid].sort(["date", ENTITY_KEY])
        assert d_night.equals(d_ref, null_equal=True)


def test_oversize_alpha_skipped(fake_night, fake_frame, fake_alphas, tmp_path):
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)
    terms = [f"ts_mean(close, {w})" for w in range(2, 42)]
    art_heavy = compile_alpha(" + ".join(terms), "99", field_catalog=CATALOG).to_dict()

    test_alphas = {
        "2": fake_alphas["2"],
        "4": fake_alphas["4"],
        "99": {
            "artifact": art_heavy,
            "settings": {"neutralization": "none", "decay": 1, "pasteurize": "off", "universe": "TOP3000"},
        },
    }
    b5 = BuildRow(
        data_build_id="b5_oversize",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={
            "curated.curated_fields_price_daily": 101,
            "curated.curated_universe_membership": 102,
            "curated.curated_fields_group_daily": 103,
            "curated.curated_fields_vwap_daily": 104,
            "curated.curated_fields_fundamental_daily": 105,
            "curated.curated_macro_daily": 106,
            "curated.curated_dim_date": 100,
        },
        ready_through={
            "curated.curated_fields_price_daily": D,
            "curated.curated_universe_membership": D,
            "curated.curated_fields_group_daily": D,
            "curated.curated_fields_vwap_daily": D,
            "curated.curated_fields_fundamental_daily": D,
            "curated.curated_macro_daily": D,
            "curated.curated_dim_date": D,
        },
        endpoint_watermark={},
    )
    res_a = phase_a(night=fake_night, build=b5, alphas=test_alphas, loader=fake_frame, cache=cache, ram_gb=0.00026, run_no=1)
    assert 99 in res_a.skipped_alphas
    for b in res_a.batches:
        assert 99 not in b.alpha_ids
        run_batch(night=fake_night, build=b5, alphas=test_alphas, batch=b, loader=fake_frame, cache=cache, run_no=1)
    drafts = phase_c_partial(night=fake_night, run_no=1, batches=res_a.batches, cache=cache)

    remaining_alphas = {"2": fake_alphas["2"], "4": fake_alphas["4"]}
    refs = reference_positions(night=fake_night, build=b5, alphas=remaining_alphas, loader=fake_frame)

    assert "99" not in drafts
    assert set(drafts.keys()) == {"2", "4"}
    for aid in remaining_alphas:
        d_night = drafts[aid].sort(["date", ENTITY_KEY])
        d_ref = refs[aid].sort(["date", ENTITY_KEY])
        assert d_night.equals(d_ref, null_equal=True)


def test_batch_reads_shared_from_cache(fake_night, fake_frame, tmp_path, monkeypatch):
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)
    test_alphas = {}
    idx = 1
    for i in range(1, 7):
        test_alphas[str(idx)] = {'artifact': compile_alpha(f'rank(close + {i})', str(idx), field_catalog=CATALOG).to_dict(), 'settings': {'neutralization': 'none', 'decay': 1, 'pasteurize': 'off', 'universe': 'TOP3000'}}; idx += 1
        test_alphas[str(idx)] = {'artifact': compile_alpha(f'rank(close + {i}) + 1.0', str(idx), field_catalog=CATALOG).to_dict(), 'settings': {'neutralization': 'none', 'decay': 1, 'pasteurize': 'off', 'universe': 'TOP3000'}}; idx += 1
    for i in range(1, 6):
        test_alphas[str(idx)] = {'artifact': compile_alpha(f'rank(close + {i}) + rank(close + {i+1})', str(idx), field_catalog=CATALOG).to_dict(), 'settings': {'neutralization': 'none', 'decay': 1, 'pasteurize': 'off', 'universe': 'TOP3000'}}; idx += 1

    b5 = BuildRow(
        data_build_id="b5_cache_read",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={
            "curated.curated_fields_price_daily": 101,
            "curated.curated_universe_membership": 102,
            "curated.curated_fields_group_daily": 103,
            "curated.curated_fields_vwap_daily": 104,
            "curated.curated_fields_fundamental_daily": 105,
            "curated.curated_macro_daily": 106,
            "curated.curated_dim_date": 100,
        },
        ready_through={
            "curated.curated_fields_price_daily": D,
            "curated.curated_universe_membership": D,
            "curated.curated_fields_group_daily": D,
            "curated.curated_fields_vwap_daily": D,
            "curated.curated_fields_fundamental_daily": D,
            "curated.curated_macro_daily": D,
            "curated.curated_dim_date": D,
        },
        endpoint_watermark={},
    )
    budget = _compute_multi_batch_budget(test_alphas, fake_frame, fake_night)
    res_a = phase_a(night=fake_night, build=b5, alphas=test_alphas, loader=fake_frame, cache=cache, ram_gb=budget, run_no=1)
    assert len(res_a.shared_nodes) > 0

    dags = {aid: DAG.from_dict(art["artifact"]["dag"]) for aid, art in test_alphas.items()}
    merged = merge_dags(dags)
    dag_dict = merged.to_dict()

    target_batch = None
    shared_nid = None
    for b in res_a.batches:
        b_targets = {str(merged.outputs.get(f"{aid}.final", merged.outputs.get(str(aid)))) for aid in b.alpha_ids}
        pruned = prune_dag(dag_dict, targets=b_targets, precomputed=res_a.shared_nodes)
        frontier = [str(n["id"]) for n in pruned.get("nodes", []) if str(n["id"]) in res_a.shared_nodes]
        if frontier:
            target_batch = b
            shared_nid = frontier[0]
            break

    assert target_batch is not None, "Ít nhất một batch phải có shared node trong frontier"
    assert shared_nid is not None

    import app.pool.night as night_mod
    orig_eval = night_mod.evaluate_dag_asof_partial
    batch_precomputed_keys = []

    def wrapped_eval(dag, frame, basis, **kwargs):
        precomputed = kwargs.get("precomputed") or {}
        batch_precomputed_keys.extend(precomputed.keys())
        return orig_eval(dag, frame, basis, **kwargs)

    monkeypatch.setattr(night_mod, "evaluate_dag_asof_partial", wrapped_eval)

    res_b = run_batch(night=fake_night, build=b5, alphas=test_alphas, batch=target_batch, loader=fake_frame, cache=cache, run_no=1)

    assert shared_nid in batch_precomputed_keys, "Shared node phải nằm trong precomputed khi đánh giá lô"
    assert shared_nid not in res_b.computed, "Shared node không được tính lại trong lô"
    assert shared_nid in target_batch.tail_rows, "Shared node phải có trong batch.tail_rows"


def test_batch_loads_only_frontier(fake_night, fake_frame, tmp_path, monkeypatch):
    from alpha_engine.asof_evaluator import cut_safe, prune_dag
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)
    test_alphas = {}
    idx = 1
    for i in range(1, 7):
        test_alphas[str(idx)] = {'artifact': compile_alpha(f'rank(close + {i})', str(idx), field_catalog=CATALOG).to_dict(), 'settings': {'neutralization': 'none', 'decay': 1, 'pasteurize': 'off', 'universe': 'TOP3000'}}; idx += 1
        test_alphas[str(idx)] = {'artifact': compile_alpha(f'rank(close + {i}) + 1.0', str(idx), field_catalog=CATALOG).to_dict(), 'settings': {'neutralization': 'none', 'decay': 1, 'pasteurize': 'off', 'universe': 'TOP3000'}}; idx += 1
    for i in range(1, 6):
        test_alphas[str(idx)] = {'artifact': compile_alpha(f'rank(close + {i}) + rank(close + {i+1})', str(idx), field_catalog=CATALOG).to_dict(), 'settings': {'neutralization': 'none', 'decay': 1, 'pasteurize': 'off', 'universe': 'TOP3000'}}; idx += 1

    b5 = BuildRow(
        data_build_id="b5_batch_frontier",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={
            "curated.curated_fields_price_daily": 101,
            "curated.curated_universe_membership": 102,
            "curated.curated_fields_group_daily": 103,
            "curated.curated_fields_vwap_daily": 104,
            "curated.curated_fields_fundamental_daily": 105,
            "curated.curated_macro_daily": 106,
            "curated.curated_dim_date": 100,
        },
        ready_through={
            "curated.curated_fields_price_daily": D,
            "curated.curated_universe_membership": D,
            "curated.curated_fields_group_daily": D,
            "curated.curated_fields_vwap_daily": D,
            "curated.curated_fields_fundamental_daily": D,
            "curated.curated_macro_daily": D,
            "curated.curated_dim_date": D,
        },
        endpoint_watermark={},
    )
    budget = _compute_multi_batch_budget(test_alphas, fake_frame, fake_night)

    res_a = phase_a(night=fake_night, build=b5, alphas=test_alphas, loader=fake_frame, cache=cache, ram_gb=budget, run_no=1)

    assert len(res_a.batches) >= 2, f"Cần ít nhất 2 lô, thực tế: {len(res_a.batches)}"
    assert len(res_a.shared_nodes) >= 2, f"Cần ít nhất 2 node chung, thực tế: {len(res_a.shared_nodes)}"

    dags = {aid: DAG.from_dict(art["artifact"]["dag"]) for aid, art in test_alphas.items()}
    merged = merge_dags(dags)
    dag_dict = merged.to_dict()
    cached_nodes_count = len(res_a.shared_nodes)

    import app.pool.night as night_mod
    orig_eval = night_mod.evaluate_dag_asof_partial
    batch_calls = []

    def wrapped_eval(dag, *args, **kwargs):
        precomp = kwargs.get("precomputed") or {}
        keep = kwargs.get("keep") or ()
        batch_calls.append({
            "dag": dag,
            "keep": set(keep),
            "precomputed_keys": set(precomp.keys()),
        })
        return orig_eval(dag, *args, **kwargs)

    monkeypatch.setattr(night_mod, "evaluate_dag_asof_partial", wrapped_eval)
    for b in res_a.batches:
        run_batch(night=fake_night, build=b5, alphas=test_alphas, batch=b, loader=fake_frame, cache=cache, run_no=1)
    monkeypatch.setattr(night_mod, "evaluate_dag_asof_partial", orig_eval)

    assert len(batch_calls) == len(res_a.batches)

    for i, call in enumerate(batch_calls):
        b = res_a.batches[i]
        b_targets = set()
        for aid in b.alpha_ids:
            out_nid = merged.outputs.get(f"{aid}.final", merged.outputs.get(str(aid)))
            if out_nid:
                b_targets.add(str(out_nid))
        b_targets |= call["keep"]

        pruned = prune_dag(dag_dict, targets=b_targets, precomputed=res_a.shared_nodes)
        frontier = {str(n["id"]) for n in pruned.get("nodes", []) if str(n["id"]) in res_a.shared_nodes}

        assert call["precomputed_keys"] <= frontier, (
            f"Lô {b.batch_no}: precomputed {call['precomputed_keys']} không phải tập con của biên {frontier}"
        )
        assert len(call["precomputed_keys"]) < cached_nodes_count, (
            f"Lô {b.batch_no}: precomputed {len(call['precomputed_keys'])} không nhỏ hơn tổng số node đã có cache {cached_nodes_count}"
        )

    drafts = phase_c_partial(night=fake_night, run_no=1, batches=res_a.batches, cache=cache)
    refs = reference_positions(night=fake_night, build=b5, alphas=test_alphas, loader=fake_frame)

    assert set(drafts.keys()) == set(test_alphas.keys())
    for aid in test_alphas:
        d_night = drafts[aid].sort(["date", ENTITY_KEY])
        d_ref = refs[aid].sort(["date", ENTITY_KEY])
        assert d_night.equals(d_ref, null_equal=True), f"Alpha {aid} positions mismatch reference_positions"


def _build(ready: dict[str, dt.date] | None = None) -> BuildRow:
    tables = {
        "curated.curated_fields_price_daily": D,
        "curated.curated_universe_membership": D,
        "curated.curated_fields_group_daily": D,
        "curated.curated_fields_vwap_daily": D,
        "curated.curated_fields_fundamental_daily": D,
        "curated.curated_macro_daily": D,
        "curated.curated_dim_date": D,
    }
    tables.update(ready or {})
    return BuildRow(
        data_build_id="b_states",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={t: i for i, t in enumerate(tables)},
        ready_through=tables,
        endpoint_watermark={},
    )


def _alpha(expr: str, aid: str, universe: str = "TOP3000") -> dict[str, Any]:
    return {
        "artifact": compile_alpha(expr, aid, field_catalog=CATALOG).to_dict(),
        "settings": {"neutralization": "none", "decay": 1, "pasteurize": "off", "universe": universe},
    }


def _merged(alphas: dict[str, Any]) -> dict[str, dict]:
    merged = merge_dags({aid: DAG.from_dict(a["artifact"]["dag"]) for aid, a in alphas.items()})
    return {str(n["id"]): n for n in merged.to_dict()["nodes"]}


def _shared_alphas() -> dict[str, Any]:
    alphas = {}
    idx = 1
    for i in range(1, 7):
        alphas[str(idx)] = _alpha(f"rank(close + {i})", str(idx)); idx += 1
        alphas[str(idx)] = _alpha(f"rank(close + {i}) + 1.0", str(idx)); idx += 1
    for i in range(1, 6):
        alphas[str(idx)] = _alpha(f"rank(close + {i}) + rank(close + {i + 1})", str(idx)); idx += 1
    return alphas


def test_phase_a_records_waiting_and_fields(fake_night, fake_frame, tmp_path):
    alphas = {"1": _alpha("rank(close)", "1"), "2": _alpha("close / net_income", "2")}
    stale = dt.date(2026, 10, 15)
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)

    res = phase_a(night=fake_night, build=_build({"curated.curated_fields_fundamental_daily": stale}),
                  alphas=alphas, loader=fake_frame, cache=cache, ram_gb=64.0, run_no=3)

    by_id = _merged(alphas)
    field_ids = {n["ref"]: nid for nid, n in by_id.items() if n.get("kind") == "field"}
    assert res.node_states[field_ids["close"]].state == "computed"

    income = res.node_states[field_ids["net_income"]]
    assert income.state == "waiting"
    assert income.run_no == 3 and income.batch_no is None
    assert income.waiting_on == {"families": {"fundamental": stale.isoformat()}, "fields": ["net_income"]}

    div_id = next(nid for nid, n in by_id.items() if field_ids["net_income"] in n.get("children", []))
    div = res.node_states[div_id]
    assert div.state == "waiting"
    assert div.waiting_on == {"families": {"fundamental": stale.isoformat()}, "fields": ["net_income"]}


def test_phase_a_marks_shared_nodes_computed(fake_night, fake_frame, tmp_path):
    alphas = _shared_alphas()
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)
    budget = _compute_multi_batch_budget(alphas, fake_frame, fake_night)

    res = phase_a(night=fake_night, build=_build(), alphas=alphas, loader=fake_frame, cache=cache,
                  ram_gb=budget, run_no=1)

    assert res.shared_nodes
    computed_shared = [n for n in res.shared_nodes if res.node_states.get(n) and res.node_states[n].state == "computed"]
    assert computed_shared
    assert all(res.node_states[n].batch_no is None for n in computed_shared)


def test_phase_a_shared_wave_failure_attaches_states(fake_night, fake_frame, tmp_path, monkeypatch):
    import app.pool.night as night_mod
    from alpha_engine.errors import NodeEvaluationError
    from app.pool.node_state import node_states_of

    alphas = _shared_alphas()
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)
    budget = _compute_multi_batch_budget(alphas, fake_frame, fake_night)

    def boom(*_a, **_k):
        raise NodeEvaluationError("nX", "ts_mean", ZeroDivisionError("chia 0")) from ZeroDivisionError("chia 0")

    monkeypatch.setattr(night_mod, "evaluate_dag_asof_partial", boom)

    with pytest.raises(NodeEvaluationError) as info:
        phase_a(night=fake_night, build=_build(), alphas=alphas, loader=fake_frame, cache=cache,
                ram_gb=budget, run_no=2)

    states = node_states_of(info.value)
    assert states["nX"].state == "failed"
    assert "chia 0" in states["nX"].error
    assert states["nX"].batch_no is None
    not_run = [s for s in states.values() if s.state == "not_run"]
    assert not_run, "các node chung còn lại của đợt phải là not_run"
    assert all(s.run_no == 2 for s in not_run)


def test_phase_a_grid_failure_without_node_id_keeps_error_on_not_run(fake_night, fake_frame, tmp_path, monkeypatch):
    import app.pool.night as night_mod
    from app.pool.node_state import node_states_of

    alphas = _shared_alphas()
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)
    budget = _compute_multi_batch_budget(alphas, fake_frame, fake_night)

    def boom(*_a, **_k):
        raise OSError("mart hỏng")

    monkeypatch.setattr(night_mod, "prepare_night_grid", boom)

    with pytest.raises(OSError) as info:
        phase_a(night=fake_night, build=_build(), alphas=alphas, loader=fake_frame, cache=cache,
                ram_gb=budget, run_no=1)

    states = node_states_of(info.value)
    assert not any(s.state == "failed" for s in states.values())
    not_run = [s for s in states.values() if s.state == "not_run"]
    assert not_run
    assert all("mart hỏng" in s.error for s in not_run)


def _single_batch(alphas: dict[str, Any], *aids: str, batch_no: int = 7) -> BatchPlan:
    by_id = _merged({a: alphas[a] for a in aids})
    return BatchPlan(batch_no=batch_no, alpha_ids=[int(a) for a in aids], node_ids=sorted(by_id), est_ram_gb=0.1)


def test_batch_success_records_computed(fake_night, fake_frame, tmp_path):
    alphas = {"1": _alpha("rank(ts_mean(close, 5))", "1")}
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)
    batch = _single_batch(alphas, "1")

    res = run_batch(night=fake_night, build=_build(), alphas=alphas, batch=batch, loader=fake_frame, cache=cache, run_no=4)

    assert res.computed
    for nid in res.computed:
        assert res.node_states[nid].state == "computed"
        assert res.node_states[nid].batch_no == 7
        assert res.node_states[nid].run_no == 4


def test_batch_failure_with_node_id(fake_night, fake_frame, tmp_path, monkeypatch):
    import app.pool.night as night_mod
    from alpha_engine.errors import NodeEvaluationError
    from app.pool.node_state import node_states_of

    alphas = {"1": _alpha("rank(ts_mean(close, 5))", "1")}
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)
    batch = _single_batch(alphas, "1")
    by_id = _merged(alphas)
    rank_id = next(nid for nid, n in by_id.items() if n.get("ref") == "rank")
    mean_id = next(nid for nid, n in by_id.items() if n.get("ref") == "ts_mean")

    real_exists = cache.exists
    orig_key = night_mod.node_cache_key
    cached_key = {}

    def key(night, pk, delay, nid, *a, **k):
        ck = orig_key(night, pk, delay, nid, *a, **k)
        if nid == mean_id:
            cached_key["ck"] = ck
        return ck

    monkeypatch.setattr(night_mod, "node_cache_key", key)
    monkeypatch.setattr(cache, "exists", lambda ck: ck == cached_key.get("ck") or real_exists(ck))
    monkeypatch.setattr(cache, "get", lambda ck, **_k: None)

    def boom(*_a, **_k):
        raise NodeEvaluationError(rank_id, "rank", ZeroDivisionError("chia 0"))

    monkeypatch.setattr(night_mod, "evaluate_dag_asof_partial", boom)

    with pytest.raises(NodeEvaluationError) as info:
        run_batch(night=fake_night, build=_build(), alphas=alphas, batch=batch, loader=fake_frame, cache=cache, run_no=1)

    states = node_states_of(info.value)
    assert states[rank_id].state == "failed"
    assert "chia 0" in states[rank_id].error
    assert states[rank_id].batch_no == 7
    assert states[mean_id].state == "computed"
    others = set(batch.node_ids) - {rank_id, mean_id}
    assert others and all(states[n].state == "not_run" for n in others)


def test_batch_failure_without_node_id(fake_night, fake_frame, tmp_path, monkeypatch):
    import app.pool.night as night_mod
    from app.pool.node_state import node_states_of

    alphas = {"1": _alpha("rank(ts_mean(close, 5))", "1")}
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)
    batch = _single_batch(alphas, "1")

    def boom(*_a, **_k):
        raise OSError("nạp grid hỏng")

    monkeypatch.setattr(night_mod, "prepare_night_grid", boom)

    with pytest.raises(OSError) as info:
        run_batch(night=fake_night, build=_build(), alphas=alphas, batch=batch, loader=fake_frame, cache=cache, run_no=1)

    states = node_states_of(info.value)
    assert set(states) == set(batch.node_ids)
    assert all(s.state == "not_run" for s in states.values())


def test_batch_failure_without_node_id_ignores_cache(fake_night, fake_frame, tmp_path, monkeypatch):
    import app.pool.night as night_mod
    from app.pool.node_state import node_states_of

    alphas = {"1": _alpha("rank(ts_mean(close, 5))", "1")}
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)
    batch = _single_batch(alphas, "1")
    monkeypatch.setattr(cache, "exists", lambda ck: True)

    def boom(*_a, **_k):
        raise OSError("nạp grid hỏng")

    monkeypatch.setattr(night_mod, "prepare_night_grid", boom)

    with pytest.raises(OSError) as info:
        run_batch(night=fake_night, build=_build(), alphas=alphas, batch=batch, loader=fake_frame, cache=cache, run_no=1)

    states = node_states_of(info.value)
    assert set(states) == set(batch.node_ids)
    assert all(s.state == "not_run" for s in states.values())


def test_partition_worst_state(fake_night, fake_frame, tmp_path, monkeypatch):
    import app.pool.night as night_mod
    from alpha_engine.errors import NodeEvaluationError
    from app.pool.node_state import node_states_of

    alphas = {"1": _alpha("rank(close)", "1", "TOP3000"), "2": _alpha("rank(close)", "2", "TOP500")}
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)
    batch = _single_batch(alphas, "1", "2")
    rank_id = next(nid for nid, n in _merged(alphas).items() if n.get("ref") == "rank")

    real = night_mod.evaluate_dag_asof_partial
    calls = {"n": 0}

    def second_partition_fails(*a, **k):
        calls["n"] += 1
        if calls["n"] == 2:
            raise NodeEvaluationError(rank_id, "rank", ZeroDivisionError("chia 0"))
        return real(*a, **k)

    monkeypatch.setattr(night_mod, "evaluate_dag_asof_partial", second_partition_fails)

    with pytest.raises(NodeEvaluationError) as info:
        run_batch(night=fake_night, build=_build(), alphas=alphas, batch=batch, loader=fake_frame, cache=cache, run_no=1)

    assert calls["n"] == 2
    assert node_states_of(info.value)[rank_id].state == "failed"


def _alpha_pasteurize(expr: str, aid: str, pasteurize: str) -> dict[str, Any]:
    alpha = _alpha(expr, aid)
    alpha["settings"]["pasteurize"] = pasteurize
    return alpha


def test_batch_with_two_partitions_only_evaluates_own_nodes(fake_night, fake_frame, tmp_path):
    alphas = {
        "1": _alpha_pasteurize("rank(ts_mean(close, 5))", "1", "off"),
        "2": _alpha_pasteurize("rank(net_income / close)", "2", "on"),
    }
    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)
    batch = _single_batch(alphas, "1", "2")

    def loader(fields: list[str], *args: Any, **kwargs: Any) -> pl.DataFrame:
        keep = [c for c in fake_frame.columns if c in set(fields) | {"date", ENTITY_KEY, "in_top3000", "in_top500", BASIS_PRICE_COL, BASIS_SPLIT_COL}]
        return fake_frame.select(keep)

    res = run_batch(night=fake_night, build=_build(), alphas=alphas, batch=batch, loader=loader, cache=cache, run_no=1)

    assert res.drafts.keys() == {"1", "2"}


def test_phase_a_with_two_partitions_only_evaluates_own_shared_nodes(fake_night, fake_frame, tmp_path):
    alphas = {"1": _alpha_pasteurize("rank(ts_mean(close, 5))", "1", "off")}
    idx = 2
    for i in range(1, 7):
        alphas[str(idx)] = _alpha_pasteurize(f"rank(net_income / (close + {i}))", str(idx), "on"); idx += 1
        alphas[str(idx)] = _alpha_pasteurize(f"rank(net_income / (close + {i})) + 1.0", str(idx), "on"); idx += 1
    for i in range(1, 6):
        expr = f"rank(net_income / (close + {i})) + rank(net_income / (close + {i + 1}))"
        alphas[str(idx)] = _alpha_pasteurize(expr, str(idx), "on"); idx += 1

    def loader(fields: list[str], *args: Any, **kwargs: Any) -> pl.DataFrame:
        base = {"date", ENTITY_KEY, "in_top3000", "in_top500", BASIS_PRICE_COL, BASIS_SPLIT_COL}
        return fake_frame.select([c for c in fake_frame.columns if c in set(fields) | base])

    cache = NightCache(pafs.LocalFileSystem(), str(tmp_path), D)
    budget = _compute_multi_batch_budget(alphas, fake_frame, fake_night)

    res = phase_a(night=fake_night, build=_build(), alphas=alphas, loader=loader, cache=cache, ram_gb=budget, run_no=1)

    assert res.shared_nodes
    assert all(res.node_states[n].state == "computed" for n in res.shared_nodes if n in res.node_states)
