from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

import asyncpg

_COLUMNS = (
    "user_id, first_name, last_name, legal_name, phone, sms_consent, gender, photo_url, "
    "show_photo, show_name, country, city, university, degree, graduation_year, major, "
    "gpa, max_gpa, is_stem, is_employed, created_at, updated_at"
)


@dataclass(slots=True)
class ProfileRow:
    user_id: int
    first_name: str | None = None
    last_name: str | None = None
    legal_name: str | None = None
    phone: str | None = None
    sms_consent: bool = False
    gender: str | None = None
    photo_url: str | None = None
    show_photo: bool = False
    show_name: bool = False
    country: str | None = None
    city: str | None = None
    university: str | None = None
    degree: str | None = None
    graduation_year: int | None = None
    major: str | None = None
    gpa: float | None = None
    max_gpa: float | None = None
    is_stem: bool | None = None
    is_employed: bool | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


def _row(rec: asyncpg.Record) -> ProfileRow:
    d = dict(rec)
    for k in ("gpa", "max_gpa"):
        if d[k] is not None:
            d[k] = float(d[k])
    return ProfileRow(**d)


_GET = "select " + _COLUMNS + " from user_profiles where user_id = $1"

_SAVE_BASIC = (
    "insert into user_profiles (user_id, first_name, last_name, legal_name, phone, sms_consent, "
    "gender, photo_url, show_photo, show_name) "
    "values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10) "
    "on conflict (user_id) do update set first_name = excluded.first_name, "
    "last_name = excluded.last_name, legal_name = excluded.legal_name, phone = excluded.phone, "
    "sms_consent = excluded.sms_consent, gender = excluded.gender, photo_url = excluded.photo_url, "
    "show_photo = excluded.show_photo, show_name = excluded.show_name, updated_at = now() "
    "returning " + _COLUMNS
)

_SAVE_LOCATION = (
    "insert into user_profiles (user_id, country, city) values ($1, $2, $3) "
    "on conflict (user_id) do update set country = excluded.country, city = excluded.city, "
    "updated_at = now() returning " + _COLUMNS
)

_SAVE_EDUCATION = (
    "insert into user_profiles (user_id, university, degree, graduation_year, major, gpa, max_gpa, is_stem) "
    "values ($1, $2, $3, $4, $5, $6, $7, $8) "
    "on conflict (user_id) do update set university = excluded.university, degree = excluded.degree, "
    "graduation_year = excluded.graduation_year, major = excluded.major, gpa = excluded.gpa, "
    "max_gpa = excluded.max_gpa, is_stem = excluded.is_stem, updated_at = now() "
    "returning " + _COLUMNS
)

_SAVE_EMPLOYMENT = (
    "insert into user_profiles (user_id, is_employed) values ($1, $2) "
    "on conflict (user_id) do update set is_employed = excluded.is_employed, updated_at = now() "
    "returning " + _COLUMNS
)

_PUBLIC_PHOTO = "select photo_url from user_profiles where user_id = $1 and show_photo"

_SIMULATED_BY_DAY = (
    "select (r.created_at at time zone $2)::date as day, count(*)::int as n "
    "from alpha_runs r "
    "join research.alpha a on a.id = r.alpha_id "
    "where a.user_id = $1 and r.trigger_type = 'manual' group by 1 order by 1"
)

_SUBMITTED_BY_DAY = (
    "select (sub.submitted_at at time zone $2)::date as day, count(*)::int as n "
    "from research.alpha_submission sub "
    "join research.alpha a on a.id = sub.alpha_id "
    "where a.user_id = $1 group by 1 order by 1"
)


async def get_profile(conn, user_id: int) -> ProfileRow:
    rec = await conn.fetchrow(_GET, user_id)
    return _row(rec) if rec is not None else ProfileRow(user_id=user_id)


async def save_basic(conn, user_id: int, *, first_name, last_name, legal_name, phone,
                     sms_consent, gender, photo_url, show_photo, show_name) -> ProfileRow:
    return _row(await conn.fetchrow(
        _SAVE_BASIC, user_id, first_name, last_name, legal_name, phone,
        sms_consent, gender, photo_url, show_photo, show_name,
    ))


async def save_location(conn, user_id: int, *, country, city) -> ProfileRow:
    return _row(await conn.fetchrow(_SAVE_LOCATION, user_id, country, city))


async def save_education(conn, user_id: int, *, university, degree, graduation_year,
                         major, gpa, max_gpa, is_stem) -> ProfileRow:
    return _row(await conn.fetchrow(
        _SAVE_EDUCATION, user_id, university, degree, graduation_year, major, gpa, max_gpa, is_stem,
    ))


async def save_employment(conn, user_id: int, *, is_employed) -> ProfileRow:
    return _row(await conn.fetchrow(_SAVE_EMPLOYMENT, user_id, is_employed))


async def public_photo_url(conn, user_id: int) -> str | None:
    return await conn.fetchval(_PUBLIC_PHOTO, user_id)


async def simulated_by_day(conn, user_id: int, tz: str) -> dict[date, int]:
    return {r["day"]: r["n"] for r in await conn.fetch(_SIMULATED_BY_DAY, user_id, tz)}


async def submitted_by_day(conn, user_id: int, tz: str) -> dict[date, int]:
    return {r["day"]: r["n"] for r in await conn.fetch(_SUBMITTED_BY_DAY, user_id, tz)}
