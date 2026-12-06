from __future__ import annotations

from dataclasses import dataclass

import polars as pl
import structlog
from alpha_dsl import DAG, OPERATOR_REGISTRY_VERSION, merge_dags

from alpha_engine.entity import ENTITY_KEY
from alpha_engine.errors import EvaluationError
from alpha_engine.polars_evaluator import evaluate_artifact
from app.services.fields_needed import GROUP_COL_BY_NEUTRALIZATION

logger = structlog.get_logger()


@dataclass
class PoolFrame:
    frame: pl.DataFrame
    dedup_ratio: float
    cache_key_parts: dict


def final_output_keys(merged: DAG) -> list[str]:
    return sorted(name for name in merged.outputs if name.endswith(".final"))


def _merge_basis(artifacts: dict[str, dict]) -> dict[str, dict]:
    merged: dict[str, dict] = {}
    for alpha_id, art in artifacts.items():
        basis = art.get("basis")
        if not isinstance(basis, dict):
            raise EvaluationError("artifact thiếu chú thích nền; biên dịch lại")
        for node_id, entry in basis.items():
            if node_id in merged and merged[node_id] != entry:
                raise EvaluationError(
                    f"Node '{node_id}' có chú thích nền khác nhau giữa các artifact (alpha '{alpha_id}')")
            merged[node_id] = entry
    return merged


def materialize_pool_frame(
    artifacts: dict[str, dict], tall: pl.LazyFrame, build_id: str
) -> PoolFrame:
    dags = {alpha_id: DAG.from_dict(art["dag"]) for alpha_id, art in artifacts.items()}

    total_nodes_before = sum(len(dag.nodes) for dag in dags.values())
    merged = merge_dags(dags)
    merged_basis = _merge_basis(artifacts)
    nodes_after = len(merged.nodes)
    dedup_ratio = 0.0 if total_nodes_before == 0 else 1.0 - nodes_after / total_nodes_before

    cache_key_parts = {
        "node_ids": sorted(node.id for node in merged.nodes),
        "operator_registry_version": OPERATOR_REGISTRY_VERSION,
        "data_build_id": build_id,
    }

    keys = final_output_keys(merged)
    frame_in = tall.collect() if isinstance(tall, pl.LazyFrame) else tall
    evaluated = evaluate_artifact({"dag": merged.to_dict(), "basis": merged_basis}, frame_in)
    extra_cols = [c for c in GROUP_COL_BY_NEUTRALIZATION.values() if c in evaluated.columns]
    frame = evaluated.select(["date", ENTITY_KEY, *extra_cols, *[pl.col(merged.outputs[k]).alias(k) for k in keys]])


    logger.info(
        "pool_frame.materialized",
        nodes_before=total_nodes_before,
        nodes_after=nodes_after,
        dedup_ratio=round(dedup_ratio, 4),
        node_ids=cache_key_parts["node_ids"],
        operator_registry_version=OPERATOR_REGISTRY_VERSION,
        data_build_id=build_id,
    )
    return PoolFrame(frame=frame, dedup_ratio=dedup_ratio, cache_key_parts=cache_key_parts)
