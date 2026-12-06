from __future__ import annotations

import datetime as dt

import asyncpg
from fastapi import APIRouter, Depends, Query

from app.api.v1.endpoints.users import get_current_user
from app.db import ranking as ranking_repo
from app.db.pool import get_conn
from app.schemas.ranking import (
    LeaderboardItem,
    LeaderboardResponse,
    RankHistoryItem,
    RankHistoryResponse,
)

router = APIRouter()


@router.get("/leaderboard", response_model=LeaderboardResponse)
async def get_leaderboard(
    date: dt.date | None = None,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user_id: int | None = None,
    rank_status: str | None = None,
    db: asyncpg.Connection = Depends(get_conn),
    current_user=Depends(get_current_user),
) -> LeaderboardResponse:
    day = date if date is not None else await ranking_repo.latest_ranking_day(db)
    if day is None:
        return LeaderboardResponse(items=[], total=0)
    rows = await ranking_repo.list_leaderboard(
        db, day=day, limit=limit, offset=offset,
        user_id=user_id, rank_status=rank_status,
    )
    items = [LeaderboardItem(**r) for r in rows]
    total = await ranking_repo.count_leaderboard(
        db, day=day, user_id=user_id, rank_status=rank_status,
    )
    return LeaderboardResponse(items=items, total=total)


@router.get("/alphas/{alpha_id}/rank-history", response_model=RankHistoryResponse)
async def get_rank_history(
    alpha_id: int,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    limit: int = Query(365, ge=1, le=2000),
    offset: int = Query(0, ge=0),
    db: asyncpg.Connection = Depends(get_conn),
    current_user=Depends(get_current_user),
) -> RankHistoryResponse:
    rows = await ranking_repo.rank_history(
        db, alpha_id,
        date_from=date_from, date_to=date_to,
        limit=limit, offset=offset,
    )
    total = await ranking_repo.count_rank_history(
        db, alpha_id,
        date_from=date_from, date_to=date_to,
    )
    return RankHistoryResponse(items=[RankHistoryItem(**r) for r in rows], total=total)
