from __future__ import annotations

from datetime import date, datetime
from pydantic import BaseModel


class ChallengeDay(BaseModel):
    et_date: date
    points: int


class ChallengeLedgerRow(BaseModel):
    alpha_id: int | None = None
    alpha_name: str | None = None
    et_date: date
    points_awarded: int
    points_raw: float
    formula_version: str
    created_at: datetime


class ChallengeLeaderboardItem(BaseModel):
    rank: int
    user_id: int
    username: str
    total: int
    level: str
    alpha_count: int


class ChallengeMeResponse(BaseModel):
    total: int
    level: str
    rank: int | None = None
    alpha_count: int = 0
    next_level: str | None = None
    next_level_threshold: int | None = None
    daily: list[ChallengeDay]
    ledger: list[ChallengeLedgerRow]


class ChallengeLeaderboardResponse(BaseModel):
    items: list[ChallengeLeaderboardItem]
    total: int
