#!/usr/bin/env python3
from __future__ import annotations

import functools
import argparse
import concurrent.futures
import datetime as dt
import json
import logging
import multiprocessing
import os
from pathlib import Path
import resource
import sys
import tempfile
import threading
import time
from typing import Any, Sequence
import uuid

import polars as pl
import pyarrow.fs as pafs

REPO_ROOT = Path(__file__).resolve().parents[2]
_CANDIDATE_PATHS = [
    REPO_ROOT,
    REPO_ROOT / "packages",
    REPO_ROOT / "apps" / "worker",
    Path("/tmp/node"),
    Path("/tmp/node/packages"),
    Path("/tmp/node/app_worker"),
    Path("/tmp/node/apps/worker"),
    Path("/workspace"),
    Path("/workspace/packages"),
    Path("/workspace/apps/worker"),
]
for p in _CANDIDATE_PATHS:
    if p.exists() and str(p.resolve()) not in sys.path:
        sys.path.append(str(p.resolve()))

ALPHA_TEMPLATES = [
    "rank(close) * ts_delta(close, {w1})",
    "(ts_mean(close, 20) / close) > {thresh}",
    "close / vwap - {thresh}",
    "ts_corr(close, volume, {w1})",
    "rank(-returns) * (close > {thresh})",
    "ts_mean(ts_delta(close, 5), {w1})",
    "ts_delay(rank(volume), {w1})",
    "ts_mean(close, {w1}) / ts_mean(volume, {w1})",
    "ts_mean(ts_mean(close, 10) > 5, {w1})",
    "rank(ts_mean(volume, 20) / volume) * {thresh}",
]


class MemoryTracker:
    def __init__(self, pid: int | None = None, interval: float = 0.02) -> None:
        self.pid = pid or os.getpid()
        self.interval = interval
        self.peak_rss = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._start_ru_rss: int | None = None

    def _track(self) -> None:
        import psutil

        try:
            proc = psutil.Process(self.pid)
            while not self._stop.is_set():
                rss = proc.memory_info().rss
                if rss > self.peak_rss:
                    self.peak_rss = rss
                self._stop.wait(self.interval)
        except Exception:
            pass

    def __enter__(self) -> "MemoryTracker":
        import psutil

        try:
            proc = psutil.Process(self.pid)
            self.peak_rss = proc.memory_info().rss
        except Exception:
            self.peak_rss = 0
        if self.pid == os.getpid():
            try:
                self._start_ru_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
            except Exception:
                self._start_ru_rss = None
        else:
            self._start_ru_rss = None
        self._stop.clear()
        self._thread = threading.Thread(target=self._track, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=0.5)
        try:
            import psutil
            proc = psutil.Process(self.pid)
            rss = proc.memory_info().rss
            if rss > self.peak_rss:
                self.peak_rss = rss
        except Exception:
            pass
        if self.pid == os.getpid():
            try:
                ru_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
                if self._start_ru_rss is not None and ru_rss > self._start_ru_rss:
                    if ru_rss > self.peak_rss:
                        self.peak_rss = ru_rss
            except Exception:
                pass


def _read_cgroup_mb() -> float | None:
    try:
        cg_path = Path("/sys/fs/cgroup/memory.current")
        if cg_path.is_file():
            return round(int(cg_path.read_text().strip()) / (1024 * 1024), 2)
    except Exception:
        pass
    return None


def _get_live_peak(dag: Any = None, keep: Any = None, precomputed: Any = None) -> int | None:
    try:
        from alpha_engine.asof_evaluator import live_peak
        if callable(live_peak) and dag is not None:
            return live_peak(dag, keep=keep or (), precomputed=precomputed or ())
    except (ImportError, AttributeError, TypeError, Exception):
        pass
    return None


class StackedDaysTracker:
    def __init__(self) -> None:
        self.count = 0
        self._orig = None

    def __enter__(self) -> "StackedDaysTracker":
        self.count = 0
        try:
            import alpha_engine.asof_evaluator as ae
            self._orig = getattr(ae, "_stack_index", None)
            if self._orig is not None:
                def wrapped_stack_index(taus: Any, depth: int, n: int, days: int) -> Any:
                    try:
                        self.count += len(taus)
                    except Exception:
                        pass
                    return self._orig(taus, depth, n, days)
                ae._stack_index = wrapped_stack_index
        except Exception:
            pass
        return self

    def __exit__(self, *args: Any) -> None:
        if self._orig is not None:
            try:
                import alpha_engine.asof_evaluator as ae
                ae._stack_index = self._orig
            except Exception:
                pass


class StepsTracker:
    def __init__(self, steps_jsonl_path: Path | str) -> None:
        self.path = Path(steps_jsonl_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._origs: dict[str, Any] = {}
        self.wave_count = 0

    def emit(self, rec: dict[str, Any]) -> None:
        try:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, default=str) + "\n")
                f.flush()
        except Exception:
            pass

    def __enter__(self) -> "StepsTracker":
        import app.pool.night as night_mod
        import psutil

        func_names = [
            "merge_dags",
            "fam_of_nodes",
            "call_loader",
            "plan_batches",
            "cut_safe",
            "prepare_night_grid",
            "evaluate_dag_asof_partial",
            "plan_waves",
        ]
        proc = psutil.Process()

        for name in func_names:
            if hasattr(night_mod, name):
                orig_fn = getattr(night_mod, name)
                self._origs[name] = orig_fn

                def make_wrapper(fn_name: str, fn: Any):
                    def wrapper(*args: Any, **kwargs: Any) -> Any:
                        rss_before_mb = None
                        precomputed_count = None
                        wave_no = None
                        if fn_name == "evaluate_dag_asof_partial":
                            rss_before_mb = round(proc.memory_info().rss / (1024 * 1024), 2)
                            precomputed = kwargs.get("precomputed") or (args[3] if len(args) > 3 else ())
                            precomputed_count = len(precomputed) if precomputed else 0
                            self.wave_count += 1
                            wave_no = self.wave_count

                        with StackedDaysTracker() as st_tracker:
                            t0 = time.perf_counter()
                            res = fn(*args, **kwargs)
                            dur = time.perf_counter() - t0

                        ev_nodes = None
                        live_peak_val = None
                        if fn_name == "evaluate_dag_asof_partial":
                            dag = args[0] if len(args) > 0 else kwargs.get("dag")
                            if isinstance(dag, dict):
                                ev_nodes = len(dag.get("nodes", []))
                                keep = kwargs.get("keep") or (args[4] if len(args) > 4 else ())
                                precomputed = kwargs.get("precomputed") or (args[3] if len(args) > 3 else ())
                                live_peak_val = _get_live_peak(dag, keep=keep, precomputed=precomputed)
                        elif fn_name == "merge_dags":
                            if hasattr(res, "nodes"):
                                ev_nodes = len(res.nodes)

                        mart_bytes = 0
                        if fn_name == "call_loader":
                            if isinstance(res, tuple) and len(res) > 0 and hasattr(res[0], "estimated_size"):
                                try:
                                    mart_bytes = res[0].estimated_size()
                                except Exception:
                                    pass

                        rss_mb = round(proc.memory_info().rss / (1024 * 1024), 2)
                        cg_mb = _read_cgroup_mb()

                        rec = {
                            "step": fn_name,
                            "phase": "phase_a",
                            "duration_s": round(dur, 4),
                            "rss_mb": rss_mb,
                            "cg_mb": cg_mb,
                            "evaluated_nodes": ev_nodes,
                            "live_peak": live_peak_val,
                            "stacked_days_built": st_tracker.count,
                            "cache_bytes_read": 0,
                            "mart_bytes_read": mart_bytes,
                            "skipped_alphas": [],
                        }
                        if wave_no is not None:
                            rec["wave_no"] = wave_no
                            rec["precomputed_count"] = precomputed_count
                            rec["rss_before_mb"] = rss_before_mb
                        self.emit(rec)
                        return res

                    return wrapper

                setattr(night_mod, name, make_wrapper(name, orig_fn))
        return self

    def __exit__(self, *args: Any) -> None:
        import app.pool.night as night_mod
        for name, orig in self._origs.items():
            setattr(night_mod, name, orig)


def get_field_catalog() -> Any:
    from alpha_dsl import load_catalog_dir

    candidates = [
        os.environ.get("FIELDS_CONFIG_DIR"),
        str(REPO_ROOT / "configs" / "fields"),
        "/tmp/node/configs/fields",
        "/workspace/configs/fields",
        "configs/fields",
    ]
    for c in candidates:
        if c and Path(c).is_dir():
            return load_catalog_dir(c)
    raise FileNotFoundError("Không tìm thấy thư mục configs/fields cho FieldCatalog")


def generate_synthetic_alphas(
    n: int,
    catalog: Any,
    universe: str = "TOP3000",
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    from alpha_dsl import DAG, compile_alpha, merge_dags

    alphas: dict[str, dict[str, Any]] = {}
    distinct_exprs: set[str] = set()

    for i in range(n):
        t_idx = i % len(ALPHA_TEMPLATES)
        step = i // len(ALPHA_TEMPLATES)
        w1 = 2 + (step % 120)
        thresh = round(0.01 * (1 + (step % 120)), 4)
        expr = ALPHA_TEMPLATES[t_idx].format(w1=w1, thresh=thresh)
        distinct_exprs.add(expr)

        aid = str(i)
        art = compile_alpha(expr, aid, field_catalog=catalog).to_dict()
        alphas[aid] = {
            "artifact": art,
            "settings": {
                "neutralization": "none",
                "decay": 1,
                "pasteurize": "off",
                "universe": universe,
            },
            "expression": expr,
        }

    dags = {aid: DAG.from_dict(a["artifact"]["dag"]) for aid, a in alphas.items()}
    merged = merge_dags(dags)
    unmerged_nodes = sum(len(d.nodes) for d in dags.values())
    merged_nodes = len(merged.nodes)
    dedup_ratio = 1.0 - (merged_nodes / unmerged_nodes) if unmerged_nodes > 0 else 0.0

    stats = {
        "n_alphas": n,
        "distinct_expressions": len(distinct_exprs),
        "unmerged_nodes": unmerged_nodes,
        "merged_nodes": merged_nodes,
        "dedup_ratio": round(dedup_ratio, 4),
    }
    return alphas, stats


def build_dry_run_frame(
    start_date: dt.date = dt.date(2026, 10, 5),
    end_date: dt.date = dt.date(2026, 10, 20),
    symbols: list[str] | None = None,
) -> pl.DataFrame:
    from alpha_engine import BASIS_PRICE_COL, BASIS_SPLIT_COL
    from alpha_engine.entity import ENTITY_KEY

    if symbols is None:
        symbols = ["AAPL", "MSFT", "GOOG", "AMZN", "META", "NVDA", "TSLA", "BRK", "JPM", "V"]

    days = []
    curr = start_date
    while curr <= end_date:
        days.append(curr)
        curr += dt.timedelta(days=1)

    rows = []
    for d in days:
        day_offset = (d - start_date).days
        for i, s in enumerate(symbols):
            rows.append({
                "date": d,
                ENTITY_KEY: s,
                "close": 100.0 + i * 10.0 + day_offset * 0.5,
                "open": 99.0 + i * 10.0 + day_offset * 0.5,
                "high": 105.0 + i * 10.0 + day_offset * 0.5,
                "low": 95.0 + i * 10.0 + day_offset * 0.5,
                "volume": 10000.0 + i * 500.0 + day_offset * 100.0,
                "vwap": 101.0 + i * 10.0 + day_offset * 0.5,
                "returns": 0.005 * ((i % 5) - 2),
                "in_top3000": True,
                "in_top500": (i < len(symbols) // 2),
                BASIS_PRICE_COL: 1.0,
                BASIS_SPLIT_COL: 1.0,
                "vendor_sector": "Tech" if i % 2 == 0 else "Finance",
                "vendor_industry": "Software" if i % 2 == 0 else "Banking",
                "sector": "Tech" if i % 2 == 0 else "Finance",
                "industry": "Software" if i % 2 == 0 else "Banking",
                "adv20": 10000.0 + i * 500.0 + day_offset * 100.0,
                "adv30": 10000.0 + i * 500.0 + day_offset * 100.0,
                "cap": 1_000_000_000.0 + i * 10_000_000.0,
                "dollar_volume": 1_000_000.0 + i * 10_000.0,
            })
    return pl.DataFrame(rows)


def get_cache_size_bytes(fs: pafs.FileSystem, prefix: str) -> int:
    try:
        selector = pafs.FileSelector(prefix, recursive=True)
        infos = fs.get_file_info(selector)
        return sum(i.size for i in infos if i.type == pafs.FileType.File)
    except Exception:
        return 0


def _worker_batch_task(
    night: Any,
    build: Any,
    alphas: dict[str, Any],
    batch: Any,
    loader_mode: str,
    loader_frame: Any,
    fs_type: str,
    cache_prefix: str,
    night_d: dt.date,
    run_no: int = 1,
    steps_jsonl: str | None = None,
) -> dict[str, Any]:
    from app.pool.night import run_batch
    from app.pool.night_cache import NightCache
    import psutil

    if fs_type == "local":
        fs = pafs.LocalFileSystem()
        cache = NightCache(fs=fs, prefix=cache_prefix, night_d=night_d)
    else:
        base_cache = NightCache.from_env(night_d)
        cache = NightCache(fs=base_cache.fs, prefix=cache_prefix, night_d=night_d)

    cache_bytes_read = 0
    orig_cache_get = cache.get

    def wrapped_cache_get(*a: Any, **k: Any) -> Any:
        nonlocal cache_bytes_read
        val = orig_cache_get(*a, **k)
        if val is not None and hasattr(val, "estimated_size"):
            try:
                cache_bytes_read += val.estimated_size()
            except Exception:
                pass
        return val

    cache.get = wrapped_cache_get

    orig_cache_get_frame = getattr(cache, "get_frame", None)
    if orig_cache_get_frame is not None:
        def wrapped_cache_get_frame(*a: Any, **k: Any) -> Any:
            nonlocal cache_bytes_read
            val = orig_cache_get_frame(*a, **k)
            if val is not None and hasattr(val, "estimated_size"):
                try:
                    cache_bytes_read += val.estimated_size()
                except Exception:
                    pass
            return val

        cache.get_frame = wrapped_cache_get_frame

    mart_bytes_read = 0
    if loader_mode == "iceberg":
        from alpha_engine.iceberg_reader import load_fields
        orig_loader = load_fields

        @functools.wraps(orig_loader)
        def wrapped_loader(*a: Any, **k: Any) -> Any:
            nonlocal mart_bytes_read
            res = orig_loader(*a, **k)
            df = res[0] if isinstance(res, tuple) else res
            if df is not None and hasattr(df, "estimated_size"):
                try:
                    mart_bytes_read += df.estimated_size()
                except Exception:
                    pass
            return res

        actual_loader = wrapped_loader
    else:
        def wrapped_loader(fields: Any, start: Any, end: Any, **k: Any) -> Any:
            nonlocal mart_bytes_read
            if loader_frame is not None and hasattr(loader_frame, "estimated_size"):
                try:
                    mart_bytes_read += loader_frame.estimated_size()
                except Exception:
                    pass
            return loader_frame, None

        actual_loader = wrapped_loader

    orig_ev = None
    if steps_jsonl:
        try:
            import app.pool.night as night_mod
            orig_ev = getattr(night_mod, "evaluate_dag_asof_partial", None)
            if orig_ev is not None:
                def wrapped_ev(*args: Any, **kwargs: Any) -> Any:
                    t0_ev = time.perf_counter()
                    res = orig_ev(*args, **kwargs)
                    dur_ev = time.perf_counter() - t0_ev
                    dag = args[0] if len(args) > 0 else kwargs.get("dag")
                    ev_nodes = len(dag.get("nodes", [])) if isinstance(dag, dict) else None
                    rss = round(psutil.Process().memory_info().rss / (1024 * 1024), 2)
                    ev_rec = {
                        "step": "evaluate_dag_asof_partial",
                        "phase": "phase_b",
                        "duration_s": round(dur_ev, 4),
                        "rss_mb": rss,
                        "cg_mb": _read_cgroup_mb(),
                        "evaluated_nodes": ev_nodes,
                        "live_peak": _get_live_peak(dag),
                        "stacked_days_built": 0,
                        "cache_bytes_read": 0,
                        "mart_bytes_read": 0,
                    }
                    try:
                        with open(steps_jsonl, "a", encoding="utf-8") as f:
                            f.write(json.dumps(ev_rec, default=str) + "\n")
                            f.flush()
                    except Exception:
                        pass
                    return res

                night_mod.evaluate_dag_asof_partial = wrapped_ev
        except Exception:
            pass

    try:
        with StackedDaysTracker() as st_tracker, MemoryTracker() as tracker:
            t0 = time.perf_counter()
            res_b = run_batch(
                night=night,
                build=build,
                alphas=alphas,
                batch=batch,
                loader=actual_loader,
                cache=cache,
                run_no=run_no,
            )
            duration_s = time.perf_counter() - t0
    finally:
        if orig_ev is not None:
            try:
                import app.pool.night as night_mod
                night_mod.evaluate_dag_asof_partial = orig_ev
            except Exception:
                pass

    evaluated_nodes = len(res_b.computed) if hasattr(res_b, "computed") else len(batch.node_ids)
    drafts_count = len(res_b.drafts) if hasattr(res_b, "drafts") else 0

    from alpha_dsl import DAG, merge_dags
    batch_dags = {}
    for aid, a in alphas.items():
        if isinstance(a, dict) and "artifact" in a and isinstance(a["artifact"], dict) and "dag" in a["artifact"]:
            batch_dags[aid] = DAG.from_dict(a["artifact"]["dag"])
    batch_merged_dag_dict = merge_dags(batch_dags).to_dict() if batch_dags else None
    live_peak_val = _get_live_peak(batch_merged_dag_dict)

    cg_mb = _read_cgroup_mb()
    peak_rss_mb = round(tracker.peak_rss / (1024 * 1024), 2)

    if steps_jsonl:
        batch_rec = {
            "step": f"batch_{batch.batch_no}",
            "batch_no": batch.batch_no,
            "phase": "phase_b",
            "duration_s": round(duration_s, 4),
            "rss_mb": peak_rss_mb,
            "cg_mb": cg_mb,
            "alpha_count": len(alphas),
            "batch_alpha_count": len(batch.alpha_ids),
            "est_ram_gb": batch.est_ram_gb,
            "evaluated_nodes": evaluated_nodes,
            "live_peak": live_peak_val,
            "stacked_days_built": st_tracker.count,
            "cache_bytes_read": cache_bytes_read,
            "mart_bytes_read": mart_bytes_read,
        }
        try:
            with open(steps_jsonl, "a", encoding="utf-8") as f:
                f.write(json.dumps(batch_rec, default=str) + "\n")
                f.flush()
        except Exception:
            pass

    return {
        "batch_no": batch.batch_no,
        "pid": os.getpid(),
        "duration_s": round(duration_s, 4),
        "peak_rss_bytes": tracker.peak_rss,
        "peak_rss_mb": peak_rss_mb,
        "node_count": len(batch.node_ids),
        "alpha_count": len(alphas),
        "batch_alpha_count": len(batch.alpha_ids),
        "est_ram_gb": batch.est_ram_gb,
        "computed_count": evaluated_nodes,
        "drafts_count": drafts_count,
        "cache_bytes_read": cache_bytes_read,
        "mart_bytes_read": mart_bytes_read,
        "stacked_days_built": st_tracker.count,
        "live_peak": live_peak_val,
        "cg_mb": cg_mb,
    }


def _worker_phase_a_task(
    night: Any,
    build: Any,
    alphas: dict[str, Any],
    loader_mode: str,
    loader_frame: Any,
    fs_type: str,
    cache_prefix: str,
    session_d: dt.date,
    batch_ram_gb: float,
    run_no: int = 1,
    steps_jsonl: str | None = None,
) -> tuple[Any, dict[str, Any]]:
    import os
    import psutil
    from app.pool.night import phase_a
    from app.pool.night_cache import NightCache

    if fs_type == "local":
        cache_fs = pafs.LocalFileSystem()
        cache = NightCache(fs=cache_fs, prefix=cache_prefix, night_d=session_d)
    else:
        base_cache = NightCache.from_env(session_d)
        cache_fs = base_cache.fs
        cache = NightCache(fs=cache_fs, prefix=cache_prefix, night_d=session_d)

    if loader_mode == "iceberg":
        from alpha_engine.iceberg_reader import load_fields
        loader = load_fields
    else:
        loader = loader_frame

    steps_tracker = StepsTracker(steps_jsonl) if steps_jsonl else None

    with MemoryTracker() as tracker_a:
        t0_a = time.perf_counter()
        if steps_tracker:
            with steps_tracker:
                res_a = phase_a(
                    night=night,
                    build=build,
                    alphas=alphas,
                    loader=loader,
                    cache=cache,
                    ram_gb=batch_ram_gb,
                    run_no=run_no,
                )
        else:
            res_a = phase_a(
                night=night,
                build=build,
                alphas=alphas,
                loader=loader,
                cache=cache,
                ram_gb=batch_ram_gb,
                run_no=run_no,
            )
        duration_a = time.perf_counter() - t0_a

    peak_rss_mb = round(tracker_a.peak_rss / (1024 * 1024), 2)
    cg_mb = _read_cgroup_mb()

    skipped_list = (
        sorted(res_a.skipped_alphas.keys())
        if hasattr(res_a, "skipped_alphas") and isinstance(res_a.skipped_alphas, dict)
        else (sorted(res_a.skipped_alphas) if hasattr(res_a, "skipped_alphas") else [])
    )

    if steps_tracker:
        steps_tracker.emit({
            "step": "phase_a",
            "phase": "phase_a",
            "duration_s": round(duration_a, 4),
            "rss_mb": peak_rss_mb,
            "cg_mb": cg_mb,
            "batches_count": len(res_a.batches),
            "shared_nodes_count": len(res_a.shared_nodes),
            "skipped_alphas": skipped_list,
            "skipped_alphas_count": len(skipped_list),
        })

    metrics = {
        "pid": os.getpid(),
        "duration_s": duration_a,
        "peak_rss_bytes": tracker_a.peak_rss,
        "peak_rss_mb": peak_rss_mb,
        "cg_mb": cg_mb,
        "skipped_list": skipped_list,
    }
    return res_a, metrics


def run_scale_bench(
    n: int,
    runners: int = 1,
    batch_ram_gb: float = 4.0,
    session_d: dt.date | None = None,
    build_id: str | None = None,
    cache_dir: str | None = None,
    dry_run: bool = False,
    keep_cache: bool = False,
    pool: str = "synthetic",
    steps_jsonl: str | Path | None = None,
) -> dict[str, Any]:
    from app.pool.night import phase_a, phase_c_partial
    from app.pool.night_cache import NightCache
    from app.pool.session import Night
    from pipelines.modeling.build_log import BuildRow

    catalog = get_field_catalog()
    if pool == "diverse":
        from scripts.dev.pool_bench_pools import (
            compilable,
            generate_diverse_alphas,
            load_101,
            load_is_passed,
        )

        doc_101 = REPO_ROOT / "docs" / "reference" / "worldquant-101-formulaic-alphas.md"
        doc_is = REPO_ROOT / "docs" / "research" / "is-passed-alphas.md"
        bases, _ = compilable(load_101(doc_101) + load_is_passed(doc_is), catalog)
        alphas, dedup_stats = generate_diverse_alphas(n, catalog, bases)
    else:
        alphas, dedup_stats = generate_synthetic_alphas(n, catalog)

    if dry_run:
        session_d = session_d or dt.date(2026, 10, 20)
        target_d = session_d + dt.timedelta(days=1)
        night = Night(session_d=session_d, target=target_d)
        build = BuildRow(
            data_build_id=build_id or "bench_dry_run_build",
            finished_at=dt.datetime.now(dt.timezone.utc),
            snapshot_ids={
                "curated.curated_fields_price_daily": 1,
                "curated.curated_fields_vwap_daily": 2,
                "curated.curated_dim_date": 3,
                "curated.curated_universe_membership": 4,
            },
            ready_through={
                "curated.curated_fields_price_daily": session_d,
                "curated.curated_fields_vwap_daily": session_d,
                "curated.curated_dim_date": session_d,
                "curated.curated_universe_membership": session_d,
            },
            endpoint_watermark={},
        )
        loader_frame = build_dry_run_frame(
            start_date=session_d - dt.timedelta(days=15),
            end_date=session_d,
        )
        loader = loader_frame
        loader_mode = "frame"
    else:
        from pyiceberg.catalog import load_catalog
        from alpha_engine.iceberg_reader import load_fields
        from pipelines.modeling.build_log import build_by_id, latest_build

        iceberg_cat = load_catalog("default")
        if build_id:
            build = build_by_id(iceberg_cat, build_id)
        else:
            build = latest_build(iceberg_cat)

        if session_d is None:
            session_d = build.ready_through.get("curated.curated_fields_price_daily")
            if session_d is None:
                session_d = dt.date.today()

        try:
            from common.publication_calendar import SessionCalendar
            from app.pool.session import get_calendar

            cal = get_calendar()
            target_d = cal.next_business_day("NYSE", session_d)
        except Exception:
            target_d = session_d + dt.timedelta(days=1)

        night = Night(session_d=session_d, target=target_d)
        loader = load_fields
        loader_mode = "iceberg"
        loader_frame = None

    bench_uuid = uuid.uuid4().hex[:12]
    if cache_dir or dry_run:
        fs_type = "local"
        base_dir = cache_dir or tempfile.gettempdir()
        cache_prefix = str(Path(base_dir).resolve() / f"bench_pool_{bench_uuid}_{session_d.isoformat()}")
        cache_fs = pafs.LocalFileSystem()
        cache = NightCache(fs=cache_fs, prefix=cache_prefix, night_d=session_d)
    else:
        fs_type = "s3"
        cache_prefix = f"lakehouse/pool-bench-cache/{bench_uuid}/{session_d.isoformat()}"
        base_cache = NightCache.from_env(session_d)
        cache_fs = base_cache.fs
        cache = NightCache(fs=cache_fs, prefix=cache_prefix, night_d=session_d)

    peak_cache_bytes = 0

    def sample_cache() -> None:
        nonlocal peak_cache_bytes
        sz = get_cache_size_bytes(cache_fs, cache_prefix)
        if sz > peak_cache_bytes:
            peak_cache_bytes = sz

    t_total_start = time.perf_counter()
    steps_tracker = StepsTracker(steps_jsonl) if steps_jsonl else None
    try:
        sample_cache()
        steps_jsonl_str = str(steps_jsonl) if steps_jsonl else None
        ctx = multiprocessing.get_context("spawn")
        with concurrent.futures.ProcessPoolExecutor(
            max_workers=1,
            mp_context=ctx,
            max_tasks_per_child=1,
        ) as executor_a:
            fut_a = executor_a.submit(
                _worker_phase_a_task,
                night,
                build,
                alphas,
                loader_mode,
                loader_frame,
                fs_type,
                cache_prefix,
                session_d,
                batch_ram_gb,
                1,
                steps_jsonl_str,
            )
            res_a, metrics_a = fut_a.result()
        sample_cache()

        duration_a = metrics_a["duration_s"]
        peak_rss_a_mb = metrics_a["peak_rss_mb"]
        pid_a = metrics_a["pid"]
        skipped_list = metrics_a["skipped_list"]

        t0_b = time.perf_counter()
        batch_metrics: list[dict[str, Any]] = []

        if res_a.batches:
            steps_jsonl_str = str(steps_jsonl) if steps_jsonl else None
            ctx = multiprocessing.get_context("spawn")
            with concurrent.futures.ProcessPoolExecutor(
                max_workers=runners,
                mp_context=ctx,
                max_tasks_per_child=1,
            ) as executor:
                futures = [
                    executor.submit(
                        _worker_batch_task,
                        night,
                        build,
                        {str(a): alphas[str(a)] for a in batch.alpha_ids},
                        batch,
                        loader_mode,
                        loader_frame,
                        fs_type,
                        cache_prefix,
                        session_d,
                        1,
                        steps_jsonl_str,
                    )
                    for batch in res_a.batches
                ]
                for fut in futures:
                    res_metric = fut.result()
                    batch_metrics.append(res_metric)
                    sample_cache()
            wall_duration_b = time.perf_counter() - t0_b
        else:
            wall_duration_b = 0.0

        sample_cache()

        with MemoryTracker() as tracker_c:
            t0_c = time.perf_counter()
            drafts = phase_c_partial(
                night=night,
                run_no=1,
                batches=res_a.batches,
                cache=cache,
                conn=None,
            )
            duration_c = time.perf_counter() - t0_c
        sample_cache()

    finally:
        if not keep_cache:
            try:
                cache.drop_night()
            except Exception:
                pass

    total_duration_s = time.perf_counter() - t_total_start

    runner_peak_rss_mb = max((m["peak_rss_mb"] for m in batch_metrics), default=0.0)
    runner_peak_rss_bytes = max((m["peak_rss_bytes"] for m in batch_metrics), default=0)
    overall_peak_rss_mb = max(
        peak_rss_a_mb,
        round(tracker_c.peak_rss / (1024 * 1024), 2),
        runner_peak_rss_mb,
    )

    summary = {
        "n_alphas": n,
        "runners": runners,
        "batch_ram_gb": batch_ram_gb,
        "session_d": session_d.isoformat(),
        "target_d": night.target.isoformat(),
        "build_id": build.data_build_id,
        "dry_run": dry_run,
        "cache_type": fs_type,
        "cache_prefix": cache_prefix,
        "dedup": dedup_stats,
        "phases": {
            "phase_a": {
                "pid": pid_a,
                "duration_s": round(duration_a, 4),
                "peak_rss_mb": peak_rss_a_mb,
                "shared_nodes_count": len(res_a.shared_nodes),
                "batches_count": len(res_a.batches),
                "skipped_alphas": skipped_list,
                "skipped_alphas_count": len(skipped_list),
            },
            "phase_b": {
                "wall_duration_s": round(wall_duration_b, 4),
                "sum_batch_duration_s": round(sum(m["duration_s"] for m in batch_metrics), 4),
                "peak_rss_mb": runner_peak_rss_mb,
                "batches": batch_metrics,
            },
            "phase_c": {
                "duration_s": round(duration_c, 4),
                "drafts_gathered": len(drafts) if isinstance(drafts, dict) else 0,
                "peak_rss_mb": round(tracker_c.peak_rss / (1024 * 1024), 2),
            },
        },
        "overall": {
            "total_duration_s": round(total_duration_s, 4),
            "peak_rss_mb": overall_peak_rss_mb,
            "peak_cache_size_bytes": peak_cache_bytes,
            "peak_cache_size_mb": round(peak_cache_bytes / (1024 * 1024), 2),
        },
    }
    return summary


def format_summary_table(summary: dict[str, Any]) -> str:
    cfg = summary
    dedup = summary["dedup"]
    pa = summary["phases"]["phase_a"]
    pb = summary["phases"]["phase_b"]
    pc = summary["phases"]["phase_c"]
    ov = summary["overall"]

    lines = [
        "=" * 80,
        "POOL SCALE BENCHMARK SUMMARY (Task 11 / Spec II §5.8, §5.9)",
        "=" * 80,
        f"Alphas (N):         {cfg['n_alphas']}",
        f"Runners:            {cfg['runners']}",
        f"Batch RAM Target:   {cfg['batch_ram_gb']} GB",
        f"Session Date:       {cfg['session_d']} -> Target: {cfg['target_d']}",
        f"Data Build ID:      {cfg['build_id']}",
        f"Dry-run Mode:       {cfg['dry_run']}",
        f"Cache Type:         {cfg['cache_type']} ({cfg['cache_prefix']})",
        "-" * 80,
        "DAG & Dedup Statistics:",
        f"  Total Unmerged Nodes: {dedup['unmerged_nodes']}",
        f"  Total Merged Nodes:   {dedup['merged_nodes']}",
        f"  Dedup Ratio:          {dedup['dedup_ratio'] * 100:.2f}%",
        f"  Shared Nodes:         {pa['shared_nodes_count']}",
        f"  Batches Planned:      {pa['batches_count']}",
        f"  Skipped Alphas:       {pa.get('skipped_alphas_count', 0)}",
        "-" * 80,
        "Execution Timings & RAM:",
        f"  Phase A (Plan & Shared):  {pa['duration_s']:>8.2f} s  | Peak RSS: {pa['peak_rss_mb']:>8.2f} MB",
        f"  Phase B (Batches Wall):   {pb['wall_duration_s']:>8.2f} s  | Peak RSS: {pb['peak_rss_mb']:>8.2f} MB",
        f"  Phase C (Gather Drafts):  {pc['duration_s']:>8.2f} s  | Peak RSS: {pc['peak_rss_mb']:>8.2f} MB",
        f"  TOTAL DURATION:           {ov['total_duration_s']:>8.2f} s  | Max RSS:  {ov['peak_rss_mb']:>8.2f} MB",
        f"  Peak Cache Size:          {ov['peak_cache_size_mb']:>8.2f} MB ({ov['peak_cache_size_bytes']} bytes)",
        "-" * 80,
        "Batch Breakdown:",
        f"  {'Batch':<6} | {'Alphas':<6} | {'Nodes':<6} | {'Duration (s)':<12} | {'Peak RSS (MB)':<13} | {'PID':<8}",
        f"  {'-'*6}-|-{'-'*6}-|-{'-'*6}-|-{'-'*12}-|-{'-'*13}-|-{'-'*8}",
    ]

    for b in pb["batches"]:
        lines.append(
            f"  {b['batch_no']:<6} | {b['alpha_count']:<6} | {b['node_count']:<6} | "
            f"{b['duration_s']:<12.2f} | {b['peak_rss_mb']:<13.2f} | {b['pid']:<8}"
        )

    lines.append("=" * 80)
    return "\n".join(lines)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Đo quy mô pool DAG theo node và số runner (Spec II §5.8, Task 11)"
    )
    parser.add_argument(
        "--n",
        type=int,
        default=100,
        help="Số lượng alpha giả cần dựng (mặc định: 100, đo: 100 hoặc 1000)",
    )
    parser.add_argument(
        "--runners",
        type=int,
        default=1,
        choices=[1, 2, 4, 8],
        help="Số tiến trình runner chạy song song pha B (1, 2, 4)",
    )
    parser.add_argument(
        "--batch-ram-gb",
        type=float,
        default=4.0,
        help="Ngân sách RAM mỗi lô (GB) để lập kế hoạch chia lô (mặc định: 4.0)",
    )
    parser.add_argument(
        "--date",
        type=str,
        default=None,
        help="Phiên đêm D (YYYY-MM-DD), mặc định: lấy từ build hoặc phiên gần nhất",
    )
    parser.add_argument(
        "--build-id",
        type=str,
        default=None,
        help="Build ID trong curated_build_log cần ghim dữ liệu (mặc định: latest_build)",
    )
    parser.add_argument(
        "--cache-dir",
        type=str,
        default=None,
        help="Thư mục cache cục bộ (nếu chỉ định sẽ dùng LocalFileSystem thay vì S3)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Chạy trên khung dữ liệu fixture giả lập không cần kết nối Iceberg/MinIO/Postgres",
    )
    parser.add_argument(
        "--keep-cache",
        action="store_true",
        help="Không xoá tiền tố cache sau khi chạy xong (hữu ích khi debug)",
    )
    parser.add_argument(
        "--pool",
        choices=["synthetic", "diverse"],
        default="synthetic",
        help="Loại pool alpha: synthetic (mặc định) hoặc diverse (Spec §6.8)",
    )
    parser.add_argument(
        "--steps-jsonl",
        type=str,
        default=None,
        help="Đường dẫn tệp ghi JSONL số đo từng bước (pha A và pha B)",
    )
    parser.add_argument(
        "--output-json",
        type=str,
        default=None,
        help="Đường dẫn tệp ghi JSON tóm tắt",
    )
    return parser.parse_args(argv)


def main() -> int:
    try:
        multiprocessing.set_start_method("spawn", force=True)
    except RuntimeError:
        pass

    args = parse_args()
    session_d = dt.date.fromisoformat(args.date) if args.date else None

    print(
        f"Bắt đầu benchmark pool scale: N={args.n}, runners={args.runners}, "
        f"batch_ram_gb={args.batch_ram_gb}, dry_run={args.dry_run}, pool={args.pool} ...",
        file=sys.stderr,
    )

    summary = run_scale_bench(
        n=args.n,
        runners=args.runners,
        batch_ram_gb=args.batch_ram_gb,
        session_d=session_d,
        build_id=args.build_id,
        cache_dir=args.cache_dir,
        dry_run=args.dry_run,
        keep_cache=args.keep_cache,
        pool=args.pool,
        steps_jsonl=args.steps_jsonl,
    )

    table_str = format_summary_table(summary)
    print(table_str)

    print("\nJSON Summary:")
    print(json.dumps(summary, indent=2))

    if args.output_json:
        out_path = Path(args.output_json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(f"\nĐã lưu JSON tóm tắt vào: {out_path}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
