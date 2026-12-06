from __future__ import annotations

from dataclasses import dataclass

import asyncpg


@dataclass(slots=True)
class OverviewCounts:
    posts_24h: int
    comments_24h: int
    posts_7d: int
    comments_7d: int
    removed_7d: int


async def get_overview_counts(conn: asyncpg.Connection) -> OverviewCounts:
    row = await conn.fetchrow(
        """
        select
            (select count(*) from posts where created_at >= now() - interval '24 hours')::int as posts_24h,
            (select count(*) from comments where created_at >= now() - interval '24 hours')::int as comments_24h,
            (select count(*) from posts where created_at >= now() - interval '7 days')::int as posts_7d,
            (select count(*) from comments where created_at >= now() - interval '7 days')::int as comments_7d,
            (select count(*) from web_staff_audit where action in ('post.remove', 'comment.remove') and created_at >= now() - interval '7 days')::int as removed_7d
        """
    )
    return OverviewCounts(
        posts_24h=row["posts_24h"],
        comments_24h=row["comments_24h"],
        posts_7d=row["posts_7d"],
        comments_7d=row["comments_7d"],
        removed_7d=row["removed_7d"],
    )


VN_TZ = "Asia/Ho_Chi_Minh"


@dataclass(slots=True)
class DayPoint:
    date: str
    posts: int
    comments: int
    removed: int
    requests: int


@dataclass(slots=True)
class PeriodTotals:
    posts: int
    comments: int
    removed: int
    requests: int


async def _daily(conn, sql: str, prev_start, now_start) -> dict:
    recs = await conn.fetch(sql, prev_start, VN_TZ)
    return {r["d"]: r["n"] for r in recs}


async def get_stats(conn: asyncpg.Connection, days: int) -> dict:
    from datetime import timedelta

    today = await conn.fetchval("select (now() at time zone $1)::date", VN_TZ)
    start = today - timedelta(days=days - 1)
    prev_start = start - timedelta(days=days)

    def per_day(table: str, ts: str, where: str = "") -> str:
        return (
            f"select ({ts} at time zone $2)::date as d, count(*)::int as n from {table} "
            f"where {ts} >= ($1::date)::timestamp at time zone $2 {where} group by 1"
        )

    posts = await _daily(conn, per_day("posts", "created_at"), prev_start, start)
    comments = await _daily(conn, per_day("comments", "created_at"), prev_start, start)
    requests = await _daily(conn, per_day("support_requests", "created_at"), prev_start, start)
    removed_p = await _daily(
        conn, per_day("posts", "deleted_at", "and deletion_reason is not null"), prev_start, start
    )
    removed_c = await _daily(
        conn, per_day("comments", "deleted_at", "and deletion_reason is not null"), prev_start, start
    )
    removed = {d: removed_p.get(d, 0) + removed_c.get(d, 0) for d in set(removed_p) | set(removed_c)}

    series: list[DayPoint] = []
    cur = PeriodTotals(0, 0, 0, 0)
    prev = PeriodTotals(0, 0, 0, 0)
    for i in range(days * 2):
        d = prev_start + timedelta(days=i)
        vals = (posts.get(d, 0), comments.get(d, 0), removed.get(d, 0), requests.get(d, 0))
        bucket = cur if d >= start else prev
        bucket.posts += vals[0]
        bucket.comments += vals[1]
        bucket.removed += vals[2]
        bucket.requests += vals[3]
        if d >= start:
            series.append(DayPoint(d.isoformat(), *vals))

    start_sql = "($1::date)::timestamp at time zone $2"
    reasons = await conn.fetch(
        f"""
        select reason, sum(n)::int as n from (
            select deletion_reason as reason, count(*) as n from posts
            where deletion_reason is not null and deleted_at >= {start_sql} group by 1
            union all
            select deletion_reason, count(*) from comments
            where deletion_reason is not null and deleted_at >= {start_sql} group by 1
        ) x group by reason order by n desc
        """,
        start, VN_TZ,
    )
    topics = await conn.fetch(
        f"""
        select id, name, posts, comments from (
            select t.id, t.name, t.sort_order,
                (select count(*)::int from posts p
                  where p.topic_id = t.id and p.created_at >= {start_sql}) as posts,
                (select count(*)::int from comments c join posts p on p.id = c.post_id
                  where p.topic_id = t.id and c.created_at >= {start_sql}) as comments
            from topics t where t.hidden_at is null
        ) s where posts + comments > 0
        order by posts + comments desc, sort_order asc, id asc limit 6
        """,
        start, VN_TZ,
    )
    attention = await conn.fetchrow(
        """
        select count(*)::int as open_requests,
               (array_agg(id order by la asc))[1] as oldest_id,
               extract(epoch from (now() - min(la))) / 3600.0 as oldest_hours
        from (
            select r.id, greatest(r.created_at,
                (select max(c.created_at) from support_request_comments c where c.request_id = r.id)) as la
            from support_requests r where r.status = 'open'
        ) o
        """
    )
    return {
        "days": days,
        "start": start.isoformat(),
        "series": series,
        "current": cur,
        "previous": prev,
        "removed_by_reason": [(r["reason"], r["n"]) for r in reasons],
        "top_topics": [dict(t) for t in topics],
        "open_requests": attention["open_requests"],
        "oldest_open_request_id": attention["oldest_id"],
        "oldest_open_request_hours": (
            round(float(attention["oldest_hours"]), 1) if attention["oldest_hours"] is not None else None
        ),
    }


ACTIVITY_BUCKETS = ("day", "week", "week4", "month", "year")
MAX_ACTIVITY_BUCKETS = 400


def make_buckets(frm, to, bucket: str) -> list[tuple]:
    from datetime import date, timedelta

    out: list[tuple] = []
    if bucket == "day":
        d = frm
        while d <= to:
            out.append((d, d))
            d += timedelta(days=1)
    elif bucket == "week":
        d = frm
        while d <= to:
            out.append((d, min(d + timedelta(days=6), to)))
            d += timedelta(days=7)
    elif bucket == "week4":
        d = frm
        for i in range(4):
            if d > to:
                break
            end = to if i == 3 else min(d + timedelta(days=6), to)
            out.append((d, end))
            d = end + timedelta(days=1)
    elif bucket == "month":
        d = frm
        while d <= to:
            nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
            out.append((d, min(nxt - timedelta(days=1), to)))
            d = nxt
    elif bucket == "year":
        d = frm
        while d <= to:
            nxt = date(d.year + 1, 1, 1)
            out.append((d, min(nxt - timedelta(days=1), to)))
            d = nxt
    else:
        raise ValueError(f"bucket không hợp lệ: {bucket}")
    return out


async def get_activity(conn: asyncpg.Connection, frm, to, bucket: str) -> list[dict]:
    buckets = make_buckets(frm, to, bucket)
    if len(buckets) > MAX_ACTIVITY_BUCKETS:
        raise ValueError("quá nhiều khoảng")

    def daily_sql(table: str, ts: str, where: str = "") -> str:
        return (
            f"select ({ts} at time zone $3)::date as d, count(*)::int as n from {table} "
            f"where {ts} >= ($1::date)::timestamp at time zone $3 "
            f"and {ts} < (($2::date + 1)::timestamp at time zone $3) {where} group by 1"
        )

    async def run(sql: str) -> dict:
        return {r["d"]: r["n"] for r in await conn.fetch(sql, frm, to, VN_TZ)}

    posts = await run(daily_sql("posts", "created_at"))
    comments = await run(daily_sql("comments", "created_at"))
    rp = await run(daily_sql("posts", "deleted_at", "and deletion_reason is not null"))
    rc = await run(daily_sql("comments", "deleted_at", "and deletion_reason is not null"))

    from datetime import timedelta

    rows = []
    for start, end in buckets:
        totals = {"posts": 0, "comments": 0, "removed": 0}
        d = start
        while d <= end:
            totals["posts"] += posts.get(d, 0)
            totals["comments"] += comments.get(d, 0)
            totals["removed"] += rp.get(d, 0) + rc.get(d, 0)
            d += timedelta(days=1)
        rows.append({"start": start.isoformat(), "end": end.isoformat(), **totals})
    return rows
