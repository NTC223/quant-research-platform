from __future__ import annotations

from dataclasses import dataclass, field
import datetime as dt
import gc
import inspect
from typing import Any, Callable, Collection, Iterable, Mapping, Sequence

import polars as pl
import structlog

from alpha_dsl import DAG, OPERATOR_REGISTRY_VERSION, merge_dags
from alpha_engine import BASIS_PRICE_COL, BASIS_SPLIT_COL
from alpha_engine.asof_evaluator import (
    _grid_shape,
    cut_safe,
    evaluate_dag_asof_partial,
    prune_dag,
    tail_rows_needed,
)
from alpha_engine.entity import ENTITY_KEY
from alpha_engine.grid import build_grid
from alpha_engine.iceberg_reader import ENGINE_MARTS, _get_table_key, _mart_of, load_universe_membership
from alpha_engine.nan_handling import nan_handling_scope
from alpha_engine.polars_ops.cross_sectional import UNIVERSE_MASK_COLUMN

from app.pool.artifact_keys import normalize_artifact_outputs
from app.pool.batch_plan import (
    BatchPlan,
    _to_alpha_id,
    batch_safe_nodes,
    oversize_alphas,
    plan_batches,
    plan_waves,
)
from app.pool.frame import _merge_basis
from app.pool.night_cache import POOL_PIPELINE_VERSION, NightCache, cache_key, grid_fingerprint
from app.pool.night_db import bump_partial, mark_batch, write_batch_plan
from app.pool.node_state import NodeState, attach_node_states, merge_states, truncate_error, waiting_on_for
from app.pool.partition import partition_key, partition_pool
from app.pool.readiness import (
    TABLE_TO_FAMILY,
    alpha_ready,
    fam_of_nodes,
    node_ready,
    ready_through_by_family,
)
from app.pool.session import Night, get_calendar
from app.pool.window import AlphaWindowSpec, pool_window, resolve_window
from app.services.fields_needed import GROUP_COL_BY_NEUTRALIZATION, fields_needed as compute_fields_needed
from app.services.portfolio import build_weights
from app.services.settings_validation import ResolvedSettings, validate_settings
from app.services.universe_mask import (
    apply_data_delay,
    decay_signal,
    neutralize_before_decay,
    prepare_grid,
    restrict_to_universe,
)
from app.services.universe_registry import UniverseSpec, get_universe
from pipelines.modeling.build_log import BuildRow

logger = structlog.get_logger()


@dataclass(frozen=True)
class PhaseAResult:
    run_no: int
    shared_nodes: list[str]
    batches: list[BatchPlan]
    cells: int = 0
    skipped_alphas: dict[int, float] = field(default_factory=dict)
    node_states: dict[str, NodeState] = field(default_factory=dict)


def output_tail_rows(settings: ResolvedSettings) -> int:
    decay = getattr(settings, "decay", None)
    if decay is None and isinstance(settings, dict):
        decay = settings.get("decay", 1)
    return max(1, int(decay or 1))


@dataclass(frozen=True)
class BatchResult:
    computed: set[str]
    drafts: dict[str, pl.DataFrame]
    node_states: dict[str, NodeState] = field(default_factory=dict)


class PhaseCDrafts(dict):
    def __await__(self):
        async def _noop():
            return self
        return _noop().__await__()


def get_field_family(field: str, custom_mart_of: Callable[[str], str | None] | None = None) -> str:
    if custom_mart_of is not None:
        fam = custom_mart_of(field)
        if fam:
            return TABLE_TO_FAMILY.get(fam, fam)
    try:
        m = _mart_of(field)
        return TABLE_TO_FAMILY.get(m, TABLE_TO_FAMILY.get(m.split(".")[-1], m))
    except Exception:
        if field in TABLE_TO_FAMILY:
            return TABLE_TO_FAMILY[field]
        return "price"


def _partition_node_ids(dag_dict: dict[str, Any], merged: DAG, group_alphas: Iterable[str]) -> set[str]:
    targets = set()
    for aid in group_alphas:
        out_nid = merged.outputs.get(f"{aid}.final", merged.outputs.get(str(aid)))
        if out_nid:
            targets.add(out_nid)
    return {str(n["id"]) for n in prune_dag(dag_dict, targets=targets, precomputed=set()).get("nodes", [])}


def _resolve_alphas(alphas: dict[str, Any]) -> tuple[dict[str, ResolvedSettings], dict[str, UniverseSpec], dict[str, dict]]:
    resolved: dict[str, ResolvedSettings] = {}
    u_specs: dict[str, UniverseSpec] = {}
    artifacts: dict[str, dict] = {}

    for k, a in alphas.items():
        aid = str(k)
        art = a.get("artifact") if isinstance(a, dict) else getattr(a, "artifact", None)
        if art is None and isinstance(a, dict) and "code" in a:
            art = a["code"].get("artifact")
        if art is None:
            raise ValueError(f"Alpha '{aid}' thiếu artifact")
        artifacts[aid] = normalize_artifact_outputs(art, aid)

        raw_settings = a.get("settings") if isinstance(a, dict) else getattr(a, "settings", None)
        if isinstance(raw_settings, ResolvedSettings):
            s = raw_settings
        else:
            s = validate_settings(raw_settings)
        resolved[aid] = s

        u = a.get("u_spec") if isinstance(a, dict) else getattr(a, "u_spec", None)
        if u is None:
            uname = (
                (a.get("universe") if isinstance(a, dict) else None)
                or (raw_settings.get("universe") if isinstance(raw_settings, dict) else None)
                or "TOP3000"
            )
            try:
                u = get_universe(uname)
            except Exception:
                u = UniverseSpec(name=uname, mask_column=f"in_{uname.lower()}")
        u_specs[aid] = u

    return resolved, u_specs, artifacts


def call_loader(
    loader: Any,
    fields: list[str],
    start: dt.date,
    end: dt.date,
    build: Any = None,
) -> tuple[pl.DataFrame, Any]:
    if isinstance(loader, pl.DataFrame):
        return loader, None

    if not callable(loader):
        raise TypeError(f"loader must be callable or pl.DataFrame, got {type(loader)}")

    sig = inspect.signature(loader)
    kwargs: dict[str, Any] = {}
    if "build_id" in sig.parameters and build is not None:
        kwargs["build_id"] = getattr(build, "data_build_id", None)
    if "build" in sig.parameters and build is not None:
        kwargs["build"] = build

    params = list(sig.parameters.keys())
    if params and params[0] in ("catalog", "cat"):
        from pyiceberg.catalog import load_catalog
        catalog = load_catalog("default")
        res = loader(catalog, fields, start, end, **kwargs)
    else:
        res = loader(fields, start, end, **kwargs)

    if isinstance(res, tuple):
        return res[0], res[1] if len(res) > 1 else None
    return res, None


def _compute_specs_and_max_delay(
    artifacts: dict[str, Any],
    resolved: dict[str, Any],
) -> tuple[list[AlphaWindowSpec], int]:
    specs = [
        AlphaWindowSpec(
            alpha_id=int(aid),
            lookback_days=artifacts[aid].get("dependencies", {}).get("lookback_days", 0),
            decay=max(1, resolved[aid].decay),
        )
        for aid in artifacts
    ]
    max_delay = max((resolved[aid].delay for aid in artifacts), default=0)
    return specs, max_delay


def prepare_night_grid(
    night: Night,
    build: BuildRow | Any,
    loader: Any,
    fields_needed: list[str],
    u_spec: UniverseSpec,
    pasteurize_on: bool,
    delay: int,
    *,
    specs: list[AlphaWindowSpec] | None = None,
    max_delay: int | None = None,
    cal: Any = None,
    catalog: Any = None,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    end = night.session_d
    target_day = night.target

    if cal is None:
        cal = get_calendar()

    if specs is None:
        raise ValueError("specs is required for prepare_night_grid; cannot guess window size")

    effective_max_delay = max_delay if max_delay is not None else delay
    window_size = pool_window(specs) + effective_max_delay

    try:
        sessions = [d for d in cal._sessions_list if d <= end]
        start, _ = resolve_window(sessions, end, window_size)
        trading_days = [d for d in sessions if start <= d <= end]
    except Exception:
        start = end - dt.timedelta(days=int(window_size * 1.6) + 7)
        trading_days = [end]

    if target_day not in trading_days:
        trading_days.append(target_day)

    field_frame, _ = call_loader(loader, fields_needed, start, end, build=build)

    if BASIS_PRICE_COL not in field_frame.columns:
        field_frame = field_frame.with_columns(pl.lit(1.0).alias(BASIS_PRICE_COL))
    if BASIS_SPLIT_COL not in field_frame.columns:
        field_frame = field_frame.with_columns(pl.lit(1.0).alias(BASIS_SPLIT_COL))

    date_dtype = field_frame.schema["date"]
    if date_dtype in (pl.String, pl.Utf8):
        field_frame = field_frame.with_columns(pl.col("date").str.to_date())
    elif isinstance(date_dtype, pl.Datetime) or date_dtype == pl.Datetime:
        field_frame = field_frame.with_columns(pl.col("date").dt.date())

    symbols = sorted(field_frame[ENTITY_KEY].unique().to_list())

    if u_spec.mask_column in field_frame.columns:
        membership = field_frame.select(["date", ENTITY_KEY, u_spec.mask_column]).unique()
    elif catalog is not None:
        build_id = getattr(build, "data_build_id", None) if build is not None else None
        membership = load_universe_membership(
            catalog,
            start,
            end,
            build=build,
            build_id=build_id,
            columns=(u_spec.mask_column,),
        )
    else:
        try:
            from pyiceberg.catalog import load_catalog
            _cat = load_catalog("default")
            build_id = getattr(build, "data_build_id", None) if build is not None else None
            membership = load_universe_membership(
                _cat,
                start,
                end,
                build=build,
                build_id=build_id,
                columns=(u_spec.mask_column,),
            )
        except Exception as exc:
            logger.warning("prepare_night_grid.load_universe_membership_fallback", error=str(exc))
            membership = pl.DataFrame({
                "date": field_frame["date"],
                ENTITY_KEY: field_frame[ENTITY_KEY],
                u_spec.mask_column: [True] * field_frame.height,
            }).unique()

    grid = build_grid(trading_days, symbols, field_frame)
    grid = prepare_grid(grid, membership, fields_needed, pasteurize_on, mask_col=u_spec.mask_column)

    return delay_night_grid(grid, fields_needed, delay, u_spec.mask_column)


def delay_night_grid(
    grid: pl.DataFrame, fields_needed: Sequence[str], delay: int, mask_col: str,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    grid = apply_data_delay(grid, [*fields_needed, BASIS_PRICE_COL, BASIS_SPLIT_COL, UNIVERSE_MASK_COLUMN], delay)
    membership_shifted = grid.select(["date", ENTITY_KEY, pl.col(UNIVERSE_MASK_COLUMN).alias(mask_col)])
    return grid, membership_shifted


def node_cache_key(
    night: Night,
    part_key: Any,
    delay: int,
    node_id: str,
    window: Any,
    fam: frozenset[str],
    build: BuildRow | Any,
    pipeline_version: str | None = None,
    tail_rows: int | None = None,
) -> str:
    snap_ids = getattr(build, "snapshot_ids", {}) if build is not None else {}
    if not isinstance(snap_ids, dict):
        snap_ids = {}

    dim_date_snap = _get_table_key(snap_ids, "curated.curated_dim_date") or 0
    fam_snaps = {}
    for f in fam:
        if f in ENGINE_MARTS:
            val = _get_table_key(snap_ids, ENGINE_MARTS[f])
            if val is not None:
                fam_snaps[f] = int(val)

    p_ver = pipeline_version if pipeline_version is not None else POOL_PIPELINE_VERSION
    return cache_key(
        night_d=night.session_d,
        partition_key=part_key,
        delay=delay,
        registry_version=OPERATOR_REGISTRY_VERSION,
        node_id=node_id,
        window=window,
        fam_snapshots=fam_snaps,
        dim_date_snapshot=int(dim_date_snap),
        pipeline_version=p_ver,
        tail_rows=tail_rows,
    )


def compute_draft_position(
    frame_out: pl.DataFrame,
    aid: str | int,
    output_col: str,
    settings: ResolvedSettings,
    u_spec: UniverseSpec,
    membership_shifted: pl.DataFrame,
    target_day: dt.date,
) -> pl.DataFrame:
    aid_str = str(aid)
    final_col = f"{aid_str}.final"
    group_col = GROUP_COL_BY_NEUTRALIZATION.get(settings.neutralization)

    if final_col not in frame_out.columns:
        if output_col in frame_out.columns:
            df = frame_out.with_columns(pl.col(output_col).alias(final_col))
        elif aid_str in frame_out.columns:
            df = frame_out.with_columns(pl.col(aid_str).alias(final_col))
        else:
            raise KeyError(f"Cột đầu ra {final_col} hoặc {output_col} không có trong frame_out")
    else:
        df = frame_out

    needed_cols = ["date", ENTITY_KEY, final_col]
    if group_col and group_col in df.columns:
        needed_cols.append(group_col)
    df = df.select([c for c in needed_cols if c in df.columns])

    if settings.decay > 1:
        df = neutralize_before_decay(
            df,
            membership_shifted,
            [final_col],
            mask_col=u_spec.mask_column,
            neutralization=settings.neutralization,
            group_col=group_col,
        )

    df = decay_signal(df, [final_col], settings.decay)
    df = restrict_to_universe(df, membership_shifted, [final_col], mask_col=u_spec.mask_column)

    select_cols = ["date", ENTITY_KEY, pl.col(final_col).alias("signal")]
    if group_col and group_col in df.columns:
        select_cols.append(group_col)

    signal_frame = df.select(select_cols)
    weighted = build_weights(signal_frame, settings, group_col=group_col)

    target_df = (
        weighted.filter(pl.col("date") == target_day)
        .select(["date", ENTITY_KEY, "w"])
        .filter(pl.col("w").is_not_null() & ~pl.col("w").is_nan())
        .sort(["date", ENTITY_KEY])
    )
    return target_df


def phase_a(
    *,
    night: Night,
    build: BuildRow | Any,
    alphas: dict[str, Any],
    loader: Any,
    cache: NightCache,
    ram_gb: float = 4.0,
    run_no: int = 1,
    custom_mart_of: Callable[[str], str | None] | None = None,
    conn: Any = None,
    **kwargs: Any,
) -> PhaseAResult:
    resolved, u_specs, artifacts = _resolve_alphas(alphas)
    if not artifacts:
        return PhaseAResult(run_no=run_no, shared_nodes=[], batches=[], cells=0)

    specs, max_delay = _compute_specs_and_max_delay(artifacts, resolved)

    dags = {aid: DAG.from_dict(art["dag"]) for aid, art in artifacts.items()}
    merged = merge_dags(dags)
    merged_basis = _merge_basis(artifacts)
    dag_dict = merged.to_dict()

    fam_map = fam_of_nodes(dag_dict, lambda ref: get_field_family(ref, custom_mart_of))
    fam_rt = ready_through_by_family(build)

    window = (night.session_d.isoformat(), night.target.isoformat())

    alpha_outputs = {
        _to_alpha_id(aid): merged.outputs.get(f"{aid}.final", merged.outputs.get(aid, ""))
        for aid in artifacts
    }

    cal = get_calendar()
    w = pool_window(specs) + max_delay
    try:
        sessions = [d for d in cal._sessions_list if d <= night.session_d]
        start_d, _ = resolve_window(sessions, night.session_d, w)
        n_days = len([d for d in sessions if start_d <= d <= night.session_d]) + 1
    except Exception:
        n_days = w + 1

    cells = 1000
    n_symbols = max(1, cells // n_days)
    try:
        sample_frame, _ = call_loader(loader, ["close"], night.session_d, night.session_d, build=build)
        if sample_frame is not None and sample_frame.height > 0:
            n_symbols = (
                sample_frame[ENTITY_KEY].n_unique()
                if ENTITY_KEY in sample_frame.columns
                else sample_frame.height
            )
            cells = max(1, n_days * n_symbols)
        else:
            n_symbols = max(1, cells // n_days)
    except Exception:
        n_symbols = max(1, cells // n_days)

    all_fields_needed: set[str] = set()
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

    output_tail_initial: dict[str, int] = {}
    for aid in artifacts:
        out_nid = merged.outputs.get(f"{aid}.final", merged.outputs.get(aid))
        if out_nid:
            out_nid_str = str(out_nid)
            t = output_tail_rows(resolved[aid])
            output_tail_initial[out_nid_str] = max(output_tail_initial.get(out_nid_str, 0), t)
    initial_tail_rows = tail_rows_needed(dag_dict, merged_basis, output_tail_initial, n_days)

    skipped_alphas = oversize_alphas(
        dag_dict,
        alpha_outputs,
        cells=cells,
        grid_cols=grid_cols,
        ram_gb=ram_gb,
        basis=merged_basis,
        n_symbols=n_symbols,
        days=n_days,
        stack_tail=initial_tail_rows,
    )
    if skipped_alphas:
        for skip_aid, skip_ram in skipped_alphas.items():
            logger.warning("oversize_alpha", alpha_id=skip_aid, est_ram_gb=skip_ram, ram_gb=ram_gb)
        artifacts = {aid: art for aid, art in artifacts.items() if _to_alpha_id(aid) not in skipped_alphas}
        resolved = {aid: s for aid, s in resolved.items() if _to_alpha_id(aid) not in skipped_alphas}
        u_specs = {aid: u for aid, u in u_specs.items() if _to_alpha_id(aid) not in skipped_alphas}
        if not artifacts:
            return PhaseAResult(run_no=run_no, shared_nodes=[], batches=[], cells=cells, skipped_alphas=skipped_alphas)
        dags = {aid: DAG.from_dict(art["dag"]) for aid, art in artifacts.items()}
        merged = merge_dags(dags)
        merged_basis = _merge_basis(artifacts)
        dag_dict = merged.to_dict()
        fam_map = fam_of_nodes(dag_dict, lambda ref: get_field_family(ref, custom_mart_of))
        specs, max_delay = _compute_specs_and_max_delay(artifacts, resolved)
        alpha_outputs = {
            _to_alpha_id(aid): merged.outputs.get(f"{aid}.final", merged.outputs.get(aid, ""))
            for aid in artifacts
        }

    output_tail: dict[str, int] = {}
    for aid in artifacts:
        out_nid = merged.outputs.get(f"{aid}.final", merged.outputs.get(aid))
        if out_nid:
            out_nid_str = str(out_nid)
            t = output_tail_rows(resolved[aid])
            output_tail[out_nid_str] = max(output_tail.get(out_nid_str, 0), t)
    all_tail_rows = tail_rows_needed(dag_dict, merged_basis, output_tail, n_days)

    by_id = {str(n["id"]): n for n in dag_dict.get("nodes", [])}
    alpha_node_sets: dict[str, set[str]] = {}
    for aid in artifacts:
        nodes_for_alpha: set[str] = set()
        if aid in dags:
            nodes_for_alpha.update(str(node.id) for node in dags[aid].nodes)
        out_nid = merged.outputs.get(f"{aid}.final", merged.outputs.get(aid, ""))
        if out_nid:
            stack = [str(out_nid)]
            while stack:
                curr = stack.pop()
                if curr in nodes_for_alpha or curr not in by_id:
                    continue
                nodes_for_alpha.add(curr)
                for cid in by_id[curr].get("children", []):
                    stack.append(str(cid))
        alpha_node_sets[aid] = nodes_for_alpha

    leaf_fields: dict[str, set[str]] = {}
    for node in dag_dict.get("nodes", []):
        nid = str(node["id"])
        leaf_fields[nid] = {node["ref"]} if node.get("kind") == "field" else set().union(
            *(leaf_fields.get(str(c), set()) for c in node.get("children", [])))

    def _waiting(nid: str, fam: frozenset[str]) -> NodeState:
        waiting_on = waiting_on_for(fam, fam_rt, night.session_d, ())
        fields = [f for f in leaf_fields[nid] if get_field_family(f, custom_mart_of) in waiting_on["families"]]
        return NodeState(nid, "waiting", run_no, waiting_on={**waiting_on, "fields": sorted(fields)})

    node_states: list[NodeState] = []

    R: set[str] = set()
    for node in dag_dict.get("nodes", []):
        nid = str(node["id"])
        kind = node.get("kind")
        if kind == "field":
            field_fam = fam_map.get(nid, frozenset({"price", "universe"}))
            if node_ready(field_fam, fam_rt, night.session_d):
                node_states.append(NodeState(nid, "computed", run_no))
            else:
                node_states.append(_waiting(nid, field_fam))
            continue

        node_fam = fam_map.get(nid, frozenset({"price", "universe"}))
        if not node_ready(node_fam, fam_rt, night.session_d):
            node_states.append(_waiting(nid, node_fam))
            continue

        using_aids = [aid for aid, nset in alpha_node_sets.items() if nid in nset]
        if not using_aids:
            continue

        all_cached = True
        for aid in using_aids:
            s = resolved[aid]
            pk = (s.pasteurize, u_specs[aid].name, s.nan_handling)
            ck = node_cache_key(night, pk, s.delay, nid, window, node_fam, build, tail_rows=all_tail_rows.get(nid))
            if not cache.exists(ck):
                all_cached = False
                break

        if not all_cached:
            R.add(nid)
        else:
            node_states.append(NodeState(nid, "computed", run_no))

    shared_nodes, raw_batches = plan_batches(
        dag_dict,
        alpha_outputs,
        R,
        cells=cells,
        grid_cols=grid_cols,
        ram_gb=ram_gb,
        basis=merged_basis,
        n_symbols=n_symbols,
        days=n_days,
        stack_tail=all_tail_rows,
    )

    if shared_nodes:
        safe_nodes = cut_safe(dag_dict, merged_basis)
        shared_to_eval = [nid for nid in shared_nodes if nid in safe_nodes]
        if shared_to_eval:
            keys = {
                aid: {
                    "pasteurize": resolved[aid].pasteurize,
                    "universe": u_specs[aid].name,
                    "nan_handling": resolved[aid].nan_handling,
                }
                for aid in artifacts
            }
            partitioned = partition_pool(keys)

            waves = plan_waves(
                dag_dict,
                shared_to_eval,
                cells=cells,
                grid_cols=grid_cols,
                ram_gb=ram_gb,
                basis=merged_basis,
                n_symbols=n_symbols,
                days=n_days,
                stack_tail=all_tail_rows,
            )

            cached_ids: set[str] = set()
            try:
                for pk, group_alphas in partitioned.items():
                    cached_ids = set()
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

                    grid, _ = prepare_night_grid(
                        night,
                        build,
                        loader,
                        fields_needed,
                        u_spec,
                        pasteurize_on=(s.pasteurize == "on"),
                        delay=s.delay,
                        specs=specs,
                        max_delay=max_delay,
                        catalog=kwargs.get("catalog"),
                    )
                    grid_fp = grid_fingerprint(grid)

                    cached_ids = set()
                    for node in dag_dict.get("nodes", []):
                        node_id = str(node["id"])
                        if node_id in safe_nodes:
                            ck = node_cache_key(
                                night,
                                pk,
                                s.delay,
                                node_id,
                                window,
                                fam_map[node_id],
                                build,
                                tail_rows=all_tail_rows.get(node_id),
                            )
                            if cache.exists(ck):
                                cached_ids.add(node_id)

                    group_nodes = _partition_node_ids(dag_dict, merged, group_alphas)
                    for planned_wave in waves:
                        wave_nodes = [nid for nid in planned_wave if nid in group_nodes]
                        if not wave_nodes:
                            continue
                        cached_in_dag = {nid for nid in cached_ids if nid not in wave_nodes}
                        pruned = prune_dag(dag_dict, targets=wave_nodes, precomputed=cached_in_dag)
                        frontier_ids = {str(n["id"]) for n in pruned.get("nodes", []) if str(n["id"]) in cached_in_dag}

                        precomputed: dict[str, pl.Series] = {}
                        for node_id in frontier_ids:
                            ck = node_cache_key(
                                night,
                                pk,
                                s.delay,
                                node_id,
                                window,
                                fam_map[node_id],
                                build,
                                tail_rows=all_tail_rows.get(node_id),
                            )
                            cached_s = cache.get(ck, grid_fp=grid_fp)
                            if cached_s is not None and len(cached_s) == grid.height:
                                precomputed[node_id] = cached_s

                        with nan_handling_scope(s.nan_handling):
                            _, kept = evaluate_dag_asof_partial(
                                {**dag_dict, "outputs": {}},
                                grid,
                                merged_basis,
                                precomputed=precomputed,
                                keep=wave_nodes,
                                release=True,
                                locate_failure=True,
                                stack_tail=all_tail_rows,
                            )

                        for nid, series in kept.items():
                            ck = node_cache_key(
                                night,
                                pk,
                                s.delay,
                                nid,
                                window,
                                fam_map[nid],
                                build,
                                tail_rows=all_tail_rows.get(nid),
                            )
                            cache.put(ck, series, grid_fp=grid_fp)
                            cached_ids.add(str(nid))
                            node_states.append(NodeState(str(nid), "computed", run_no))

                        del kept, precomputed
                        gc.collect()
            except Exception as exc:
                failed_id = getattr(exc, "node_id", None)
                error = truncate_error(exc)
                if failed_id is not None:
                    node_states.append(NodeState(str(failed_id), "failed", run_no, error=error))
                for nid in shared_to_eval:
                    if nid != failed_id and nid not in cached_ids:
                        node_states.append(NodeState(nid, "not_run", run_no, error=None if failed_id else error))
                attach_node_states(exc, merge_states(node_states))
                raise

    batches: list[BatchPlan] = []
    for b in raw_batches:
        batch_targets = set()
        for aid in b.alpha_ids:
            out_nid = merged.outputs.get(f"{aid}.final", merged.outputs.get(str(aid)))
            if out_nid:
                batch_targets.add(str(out_nid))
        subdag = prune_dag(dag_dict, targets=batch_targets, precomputed=())
        batch_tail_rows = {
            str(n["id"]): all_tail_rows[str(n["id"])]
            for n in subdag.get("nodes", [])
            if str(n["id"]) in all_tail_rows
        }
        batches.append(
            BatchPlan(
                batch_no=b.batch_no,
                alpha_ids=b.alpha_ids,
                node_ids=b.node_ids,
                est_ram_gb=b.est_ram_gb,
                tail_rows=batch_tail_rows,
            )
        )

    logger.info(
        "phase_a.completed",
        run_no=run_no,
        shared_nodes_count=len(shared_nodes),
        batches_count=len(batches),
    )

    return PhaseAResult(
        run_no=run_no,
        shared_nodes=shared_nodes,
        batches=batches,
        cells=cells,
        skipped_alphas=skipped_alphas,
        node_states=merge_states(node_states),
    )


def run_batch(
    *,
    night: Night,
    build: BuildRow | Any,
    alphas: dict[str, Any],
    batch: BatchPlan,
    loader: Any,
    cache: NightCache,
    run_no: int = 1,
    custom_mart_of: Callable[[str], str | None] | None = None,
    conn: Any = None,
    **kwargs: Any,
) -> BatchResult:
    resolved, u_specs, artifacts = _resolve_alphas(alphas)
    specs, max_delay = _compute_specs_and_max_delay(artifacts, resolved)
    batch_aids = [str(aid) for aid in batch.alpha_ids if str(aid) in artifacts]
    if not batch_aids:
        return BatchResult(computed=set(), drafts={})

    dags = {aid: DAG.from_dict(art["dag"]) for aid, art in artifacts.items()}
    merged = merge_dags(dags)
    merged_basis = _merge_basis(artifacts)
    dag_dict = merged.to_dict()

    fam_map = fam_of_nodes(dag_dict, lambda ref: get_field_family(ref, custom_mart_of))
    fam_rt = ready_through_by_family(build)
    safe_nodes = cut_safe(dag_dict, merged_basis)
    window = (night.session_d.isoformat(), night.target.isoformat())

    computed: set[str] = set()
    drafts: dict[str, pl.DataFrame] = {}

    keys = {
        aid: {
            "pasteurize": resolved[aid].pasteurize,
            "universe": u_specs[aid].name,
            "nan_handling": resolved[aid].nan_handling,
        }
        for aid in batch_aids
    }
    partitioned = partition_pool(keys)

    node_states: list[NodeState] = []
    cached_ids: set[str] = set()
    try:
        for pk, group_alphas in partitioned.items():
            cached_ids = set()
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
                catalog=kwargs.get("catalog"),
            )
            grid_fp = grid_fingerprint(grid)

            if batch.tail_rows:
                stack_tail = dict(batch.tail_rows)
            else:
                _, days = _grid_shape(grid)
                output_tail = {}
                for aid in group_alphas:
                    out_nid = merged.outputs.get(f"{aid}.final", merged.outputs.get(str(aid)))
                    if out_nid:
                        output_tail[str(out_nid)] = output_tail_rows(resolved[aid])
                stack_tail = tail_rows_needed(dag_dict, merged_basis, output_tail, days)

            cached_ids = set()
            for node in dag_dict.get("nodes", []):
                nid = str(node["id"])
                if nid in safe_nodes:
                    k = stack_tail.get(nid)
                    ck = node_cache_key(night, pk, s.delay, nid, window, fam_map[nid], build, tail_rows=k)
                    if cache.exists(ck):
                        cached_ids.add(nid)

            group_nodes = _partition_node_ids(dag_dict, merged, group_alphas)
            keep_nodes = [
                nid for nid in batch.node_ids
                if nid in group_nodes and nid in safe_nodes and nid not in cached_ids
            ]

            for aid in group_alphas:
                out_nid = merged.outputs.get(f"{aid}.final", merged.outputs.get(str(aid)))
                if out_nid and out_nid in safe_nodes and out_nid not in cached_ids and out_nid not in keep_nodes:
                    keep_nodes.append(out_nid)

            batch_outputs = {}
            for aid in group_alphas:
                out_nid = merged.outputs.get(f"{aid}.final", merged.outputs.get(str(aid)))
                if out_nid:
                    batch_outputs[f"{aid}.final"] = out_nid
                    batch_outputs[str(aid)] = out_nid
            batch_dag = {**dag_dict, "outputs": batch_outputs}

            batch_targets = set(batch_outputs.values()) | set(keep_nodes)
            pruned_batch = prune_dag(dag_dict, targets=batch_targets, precomputed=cached_ids)
            frontier_ids = {str(n["id"]) for n in pruned_batch.get("nodes", []) if str(n["id"]) in cached_ids}

            precomputed: dict[str, pl.Series] = {}
            for nid in frontier_ids:
                k = stack_tail.get(nid)
                ck = node_cache_key(night, pk, s.delay, nid, window, fam_map[nid], build, tail_rows=k)
                cached_s = cache.get(ck, grid_fp=grid_fp)
                if cached_s is not None and len(cached_s) == grid.height:
                    precomputed[nid] = cached_s

            with nan_handling_scope(s.nan_handling):
                collected, kept = evaluate_dag_asof_partial(
                    batch_dag,
                    grid,
                    merged_basis,
                    precomputed=precomputed,
                    keep=keep_nodes,
                    release=True,
                    locate_failure=True,
                    stack_tail=stack_tail,
                )

            for nid, series in kept.items():
                k = stack_tail.get(nid)
                ck = node_cache_key(night, pk, s.delay, nid, window, fam_map[nid], build, tail_rows=k)
                cache.put(ck, series, grid_fp=grid_fp)
                computed.add(nid)

            for nid in batch.node_ids:
                if nid in group_nodes and nid not in precomputed:
                    computed.add(nid)

            for n in pruned_batch.get("nodes", []):
                node_states.append(NodeState(str(n["id"]), "computed", run_no, batch.batch_no))

            for k_out, out_nid in batch_outputs.items():
                if out_nid in collected.columns and k_out not in collected.columns:
                    collected = collected.with_columns(pl.col(out_nid).alias(k_out))


            for aid in group_alphas:
                out_nid = merged.outputs.get(f"{aid}.final", merged.outputs.get(str(aid)))
                fam_final = fam_map.get(out_nid, frozenset({"price", "universe"}))
                alpha_settings = resolved[aid]

                if alpha_ready(fam_final, alpha_settings.neutralization, fam_rt, night.session_d):
                    draft_df = compute_draft_position(
                        collected,
                        aid,
                        out_nid,
                        alpha_settings,
                        u_specs[aid],
                        membership_shifted,
                        night.target,
                    )
                    draft_key = f"draft/{run_no}/{aid}"
                    cache.put(draft_key, draft_df)
                    drafts[aid] = draft_df

            del collected, kept, precomputed
            gc.collect()
    except Exception as exc:
        failed_id = getattr(exc, "node_id", None)
        if failed_id is not None:
            node_states.append(NodeState(str(failed_id), "failed", run_no, batch.batch_no, error=truncate_error(exc)))
        for nid in batch.node_ids:
            if nid != failed_id:
                state = "computed" if failed_id is not None and nid in cached_ids else "not_run"
                node_states.append(NodeState(nid, state, run_no, batch.batch_no))
        attach_node_states(exc, merge_states(node_states))
        raise

    logger.info(
        "run_batch.completed",
        batch_no=batch.batch_no,
        computed_count=len(computed),
        drafts_count=len(drafts),
    )

    node_states.extend(NodeState(nid, "computed", run_no, batch.batch_no) for nid in computed)
    return BatchResult(computed=computed, drafts=drafts, node_states=merge_states(node_states))


def phase_c_partial(
    *,
    night: Night,
    run_no: int,
    batches: list[BatchPlan],
    cache: NightCache,
    conn: Any = None,
    data_build_id: str | None = None,
) -> Any:
    drafts = PhaseCDrafts()
    for b in batches:
        for aid in b.alpha_ids:
            draft_key = f"draft/{run_no}/{aid}"
            df = cache.get_frame(draft_key)
            if df is not None:
                drafts[str(aid)] = df

    if conn is not None:
        async def _async_bump():
            await bump_partial(conn, night.session_d, data_build_id=data_build_id)
            return drafts
        return _async_bump()

    return drafts
