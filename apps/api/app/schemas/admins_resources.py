from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel


class ResourceRunItem(BaseModel):
    run_id: int
    alpha_id: int
    user_id: int
    username: str
    trigger_type: str
    run_status: str
    outcome: str | None
    cpu_seconds: float | None
    wall_seconds: float | None
    cpu_usage_pct: float | None
    ram_usage_mb: float | None
    worker_id: str | None
    recorded_at: datetime


class ResourceRunPage(BaseModel):
    items: list[ResourceRunItem]
    total: int
    page: int
    size: int


class ResourceSummaryItem(BaseModel):
    key: str
    label: str
    run_count: int
    cpu_seconds_total: float | None
    wall_seconds_total: float | None
    ram_mb_p50: float | None
    ram_mb_p95: float | None
    ram_mb_max: float | None
    oom_count: int
    timeout_count: int


class ResourceSummaryResponse(BaseModel):
    items: list[ResourceSummaryItem]
    group_by: Literal["user", "alpha", "trigger_type"]
    date_from: date
    date_to: date
