from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class LeaderboardItem(BaseModel):
    alpha_id: int
    alpha_name: str
    author: str | None
    datetime: datetime
    rank_position: int | None
    rank_score: float | None
    rank_status: str
    metrics_snapshot: dict | None


class LeaderboardResponse(BaseModel):
    items: list[LeaderboardItem]
    total: int


class RankHistoryItem(BaseModel):
    datetime: datetime
    rank_position: int | None
    rank_score: float | None
    rank_status: str


class RankHistoryResponse(BaseModel):
    items: list[RankHistoryItem]
    total: int
