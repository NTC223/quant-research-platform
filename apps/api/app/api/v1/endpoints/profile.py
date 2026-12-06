from dataclasses import asdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.v1.endpoints.users import get_current_user
from app.db import profile as repo
from app.db.pool import get_conn
from app.db.users import UserRow as User
from app.schemas.profile import (
    BasicUpdate,
    DayCount,
    EducationUpdate,
    EmploymentUpdate,
    LocationUpdate,
    PerformanceResponse,
    PerformanceSeries,
    ProfileResponse,
    SummaryRow,
)
from app.services.profile_performance import summarize

router = APIRouter()

MAX_RANGE_DAYS = 1826


def _public_id(user_id: int) -> str:
    return f"MP{user_id:05d}"


def _response(user: User, row: repo.ProfileRow) -> ProfileResponse:
    return ProfileResponse.model_validate(
        {**asdict(row), "public_id": _public_id(user.id), "username": user.username}
    )


def _zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name) if name else ZoneInfo("UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


@router.get("", response_model=ProfileResponse)
async def get_profile(
    current_user: User = Depends(get_current_user),
    db: asyncpg.Connection = Depends(get_conn),
) -> ProfileResponse:
    return _response(current_user, await repo.get_profile(db, current_user.id))


@router.put("/basic", response_model=ProfileResponse)
async def save_basic(
    body: BasicUpdate,
    current_user: User = Depends(get_current_user),
    db: asyncpg.Connection = Depends(get_conn),
) -> ProfileResponse:
    return _response(current_user, await repo.save_basic(db, current_user.id, **body.model_dump()))


@router.put("/location", response_model=ProfileResponse)
async def save_location(
    body: LocationUpdate,
    current_user: User = Depends(get_current_user),
    db: asyncpg.Connection = Depends(get_conn),
) -> ProfileResponse:
    return _response(current_user, await repo.save_location(db, current_user.id, **body.model_dump()))


@router.put("/education", response_model=ProfileResponse)
async def save_education(
    body: EducationUpdate,
    current_user: User = Depends(get_current_user),
    db: asyncpg.Connection = Depends(get_conn),
) -> ProfileResponse:
    return _response(current_user, await repo.save_education(db, current_user.id, **body.model_dump()))


@router.put("/employment", response_model=ProfileResponse)
async def save_employment(
    body: EmploymentUpdate,
    current_user: User = Depends(get_current_user),
    db: asyncpg.Connection = Depends(get_conn),
) -> ProfileResponse:
    return _response(current_user, await repo.save_employment(db, current_user.id, **body.model_dump()))


def _series(by_day: dict[date, int], frm: date, to: date, rows) -> PerformanceSeries:
    return PerformanceSeries(
        by_day=[DayCount(date=d, count=n) for d, n in sorted(by_day.items()) if frm <= d <= to],
        summary=[SummaryRow(key=k, start=s, end=e, count=n) for k, s, e, n in rows],
    )


@router.get("/performance", response_model=PerformanceResponse)
async def get_performance(
    from_: date | None = Query(None, alias="from"),
    to: date | None = Query(None),
    current_user: User = Depends(get_current_user),
    db: asyncpg.Connection = Depends(get_conn),
) -> PerformanceResponse:
    zone = _zone(getattr(current_user, "timezone", None))
    today = datetime.now(zone).date()
    tz = zone.key
    simulated = await repo.simulated_by_day(db, current_user.id, tz)
    submitted = await repo.submitted_by_day(db, current_user.id, tz)

    since = min([current_user.created_at.astimezone(zone).date(), *simulated, *submitted])
    to = to or today
    frm = from_ or min(to, max(since, to - timedelta(days=365)))
    if frm > to:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "'from' must not be after 'to'")
    if (to - frm).days > MAX_RANGE_DAYS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Date range must not exceed 5 years")

    return PerformanceResponse(
        from_date=frm,
        to_date=to,
        submitted=_series(submitted, frm, to, summarize(submitted, today=today, frm=frm, to=to, since=since)),
        simulated=_series(simulated, frm, to, summarize(simulated, today=today, frm=frm, to=to, since=since)),
    )
