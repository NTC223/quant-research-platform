from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.schemas.admins import Role
from app.schemas.admins_moderation import QueueItemResponse


class AuditEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    actor_user_id: int | None
    actor_username: str | None
    actor_kind: Literal["staff", "cli"]
    action: str
    target_type: str
    target_id: int | None
    before: dict | None = None
    after: dict | None = None
    reason: str | None = None
    created_at: datetime
    actor_role_at_time: Role | None = None


class AuditListResponse(BaseModel):
    items: list[AuditEntryResponse]
    total: int
    page: int
    size: int
    pages: int


class OverviewResponse(BaseModel):
    posts_24h: int
    comments_24h: int
    posts_7d: int
    comments_7d: int
    removed_7d: int
    latest_posts: list[QueueItemResponse]
    latest_comments: list[QueueItemResponse]
    latest_audit: list[AuditEntryResponse]


class StatsDay(BaseModel):
    date: str
    posts: int
    comments: int
    removed: int
    requests: int


class StatsTotals(BaseModel):
    posts: int
    comments: int
    removed: int
    requests: int


class RemovedReasonCount(BaseModel):
    reason: str
    label: str
    count: int


class TopTopic(BaseModel):
    id: int
    name: str
    posts: int
    comments: int


class OverviewStatsResponse(BaseModel):
    days: int
    start: str
    series: list[StatsDay]
    current: StatsTotals
    previous: StatsTotals
    removed_by_reason: list[RemovedReasonCount]
    top_topics: list[TopTopic]
    open_requests: int
    oldest_open_request_id: int | None = None
    oldest_open_request_hours: float | None = None


class ActivityBucket(BaseModel):
    start: str
    end: str
    posts: int
    comments: int
    removed: int


class ActivityResponse(BaseModel):
    start: str
    end: str
    bucket: str
    items: list[ActivityBucket]
