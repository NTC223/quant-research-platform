from __future__ import annotations

import asyncpg
from fastapi import APIRouter, Depends, Query

from app.api.v1.endpoints.users import get_current_user
from app.db import challenge as challenge_repo
from app.db.pool import get_conn
from app.schemas.challenge import (
    ChallengeDay,
    ChallengeLeaderboardItem,
    ChallengeLeaderboardResponse,
    ChallengeLedgerRow,
    ChallengeMeResponse,
)
from app.services.challenge_points import level_for, next_level_for

router = APIRouter()


@router.get("/me", response_model=ChallengeMeResponse)
async def get_my_challenge_points(
    ledger_limit: int = Query(50, ge=1, le=500),
    ledger_offset: int = Query(0, ge=0),
    db: asyncpg.Connection = Depends(get_conn),
    current_user=Depends(get_current_user),
) -> ChallengeMeResponse:
    total, daily_rows = await challenge_repo.user_points_summary(db, current_user.id)
    cfg = challenge_repo.load_points_config()
    level = level_for(total, cfg.levels)

    daily = [ChallengeDay(**r) for r in daily_rows]
    ledger_rows = await challenge_repo.user_ledger(
        db, current_user.id, limit=ledger_limit, offset=ledger_offset
    )
    ledger = [ChallengeLedgerRow(**r) for r in ledger_rows]

    nxt = next_level_for(total, cfg.levels)
    counts = await challenge_repo.submitted_alpha_counts(db, [current_user.id])

    return ChallengeMeResponse(
        total=total,
        level=level,
        rank=await challenge_repo.user_rank(db, current_user.id),
        alpha_count=counts.get(current_user.id, 0),
        next_level=nxt[0] if nxt else None,
        next_level_threshold=nxt[1] if nxt else None,
        daily=daily,
        ledger=ledger,
    )


@router.get("/leaderboard", response_model=ChallengeLeaderboardResponse)
async def get_challenge_leaderboard(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: asyncpg.Connection = Depends(get_conn),
    current_user=Depends(get_current_user),
) -> ChallengeLeaderboardResponse:
    rows, total = await challenge_repo.leaderboard(db, limit=limit, offset=offset)
    items = [ChallengeLeaderboardItem(**r) for r in rows]
    return ChallengeLeaderboardResponse(items=items, total=total)
