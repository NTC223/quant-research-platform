import datetime as dt
from typing import Any

from pydantic import BaseModel


class NightItem(BaseModel):
    session_d: dt.date
    state: str


class StoppedBatch(BaseModel):
    run_no: int
    batch_no: int | None
    failed_node_id: str | None
    failed_node_label: str | None
    not_run_count: int
    error: str | None


class NightSummary(BaseModel):
    session_d: dt.date
    state: str
    held: bool
    held_reason: str | None
    partial_runs: int
    skipped_alphas: dict[str, float]
    current_run_no: int | None
    batches_done: int
    batches_total: int
    node_counts: dict[str, int]
    waiting_families: dict[str, dt.date | None]
    alpha_counts: dict[str, int]
    stopped_batches: list[StoppedBatch]
    merged_nodes: int
    unmerged_nodes: int
    saving_ratio: float
    updated_at: dt.datetime | None


class AlphaItem(BaseModel):
    alpha_id: int
    name: str
    status: str
    node_count: int
    note: str


class AlphaPage(BaseModel):
    items: list[AlphaItem]
    total: int


class GraphNode(BaseModel):
    id: str
    label: str
    kind: str
    state: str
    shared_count: int
    output_of: int | None


class Graph(BaseModel):
    nodes: list[GraphNode]
    edges: list[tuple[str, str]]


class NodeDetail(BaseModel):
    id: str
    label: str
    kind: str
    state: str
    waiting_on: dict[str, Any]
    error: str | None
    run_no: int | None
    batch_no: int | None
    stopped_by: StoppedBatch | None
    parent_ids: list[str]
    child_ids: list[str]
    shared_count: int
    alphas: list[AlphaItem]
    alphas_total: int
