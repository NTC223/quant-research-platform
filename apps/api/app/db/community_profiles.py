from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

_ACTIVITY_UNION = """
    select
        'post'::text as kind,
        p.id as item_id,
        p.id as post_id,
        p.title as post_title,
        p.topic_id as topic_id,
        t.name as topic_name,
        (select count(*)::int from post_votes pv where pv.post_id = p.id) as vote_count,
        (select count(*)::int from comments c where c.post_id = p.id and c.deleted_at is null) as post_comment_count,
        p.created_at as created_at,
        p.updated_at as updated_at,
        greatest(p.created_at, (select max(c.created_at) from comments c where c.post_id = p.id)) as activity_at,
        case when p.deletion_reason is not null then '' else p.body end as body,
        p.deletion_reason as removal_reason,
        p.deletion_note as removal_note
    from posts p
    join topics t on t.id = p.topic_id
    where p.author_id = $1 and {post_visible} and p.topic_id not in (select id from topics where hidden_at is not null)

    union all

    select
        'comment'::text as kind,
        c.id as item_id,
        c.post_id as post_id,
        p.title as post_title,
        p.topic_id as topic_id,
        t.name as topic_name,
        (select count(*)::int from comment_votes cv where cv.comment_id = c.id) as vote_count,
        (select count(*)::int from comments c2 where c2.post_id = p.id and c2.deleted_at is null) as post_comment_count,
        c.created_at as created_at,
        c.updated_at as updated_at,
        c.updated_at as activity_at,
        case when c.deletion_reason is not null then '' else c.body end as body,
        c.deletion_reason as removal_reason,
        c.deletion_note as removal_note
    from comments c
    join posts p on p.id = c.post_id
    join topics t on t.id = p.topic_id
    where c.author_id = $1 and p.deleted_at is null and {comment_visible} and p.topic_id not in (select id from topics where hidden_at is not null)
"""

def _post_visible(viewer: str) -> str:
    return f"(p.deleted_at is null or ({viewer}::bigint = p.author_id and p.deletion_reason is not null))"


def _comment_visible(viewer: str) -> str:
    return f"(c.deleted_at is null or ({viewer}::bigint = c.author_id and c.deletion_reason is not null))"


def _activity_union(viewer: str) -> str:
    return _ACTIVITY_UNION.format(post_visible=_post_visible(viewer), comment_visible=_comment_visible(viewer))

_BODY_EXCERPT_LIMIT = 200


@dataclass(slots=True)
class ProfileStats:
    post_count: int
    comment_count: int
    vote_count: int
    last_activity_at: datetime | None


@dataclass(slots=True)
class ActivityItem:
    kind: str
    item_id: int
    post_id: int
    post_title: str
    topic_id: int
    topic_name: str
    vote_count: int
    post_comment_count: int
    created_at: datetime
    updated_at: datetime
    body_excerpt: str
    removal_reason: str | None = None
    removal_note: str | None = None


@dataclass(slots=True)
class SiteActivityItem:
    kind: str
    item_id: int
    post_id: int
    post_title: str
    topic_id: int
    topic_name: str
    author_username: str
    vote_count: int
    post_comment_count: int
    created_at: datetime
    updated_at: datetime
    body_excerpt: str


async def get_profile_stats(conn, user_id: int) -> ProfileStats:
    post_count = await conn.fetchval(
        "select count(*) from posts where author_id = $1 and deleted_at is null and topic_id not in (select id from topics where hidden_at is not null)",
        user_id,
    )
    comment_count = await conn.fetchval(
        "select count(*) from comments c join posts p on p.id = c.post_id "
        "where c.author_id = $1 and c.deleted_at is null and p.deleted_at is null and p.topic_id not in (select id from topics where hidden_at is not null)",
        user_id,
    )
    vote_count = await conn.fetchval(
        "select "
        "(select count(*) from post_votes where user_id = $1) + "
        "(select count(*) from comment_votes where user_id = $1)",
        user_id,
    )
    last_post_at = await conn.fetchval(
        "select max(created_at) from posts where author_id = $1 and deleted_at is null and topic_id not in (select id from topics where hidden_at is not null)",
        user_id,
    )
    last_comment_at = await conn.fetchval(
        "select max(c.created_at) from comments c join posts p on p.id = c.post_id "
        "where c.author_id = $1 and c.deleted_at is null and p.deleted_at is null and p.topic_id not in (select id from topics where hidden_at is not null)",
        user_id,
    )
    candidates = [t for t in (last_post_at, last_comment_at) if t is not None]
    last_activity_at = max(candidates) if candidates else None
    return ProfileStats(
        post_count=post_count, comment_count=comment_count, vote_count=vote_count,
        last_activity_at=last_activity_at,
    )


_MD_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_MD_LINE_MARK = re.compile(r"^\s{0,3}(#{1,6}|>|[-*+]|\d+\.)\s+", re.MULTILINE)
_MD_INLINE = re.compile(r"(\*\*|__|~~|`)")


def plain_excerpt(markdown: str, limit: int = _BODY_EXCERPT_LIMIT) -> str:
    text = _MD_IMAGE.sub("", markdown)
    text = _MD_LINK.sub(r"\1", text)
    text = _MD_LINE_MARK.sub("", text)
    text = _MD_INLINE.sub("", text)
    text = " ".join(text.split())
    return text[:limit] + "…" if len(text) > limit else text


def _activity_row(rec) -> ActivityItem:
    d = dict(rec)
    body = d.pop("body")
    d.pop("activity_at")
    return ActivityItem(body_excerpt=plain_excerpt(body), **d)


_ACTIVITY_ORDER = {
    "newest": "created_at desc, item_id desc",
    "recent": "activity_at desc, item_id desc",
    "votes": "vote_count desc, created_at desc, item_id desc",
    "comments": "post_comment_count desc, created_at desc, item_id desc",
}


def _check_kind(kind: str | None) -> None:
    if kind not in (None, "post", "comment"):
        raise ValueError(f"kind không hợp lệ: {kind}")


async def list_user_activity(
    conn, user_id: int, *, kind: str | None = None, sort: str = "newest",
    skip: int = 0, limit: int = 20, viewer_id: int | None = None,
) -> list[ActivityItem]:
    if sort not in _ACTIVITY_ORDER:
        raise ValueError(f"sort không nằm trong whitelist: {sort}")
    _check_kind(kind)
    recs = await conn.fetch(
        f"select * from ({_activity_union('$5')}) activity "
        "where ($4::text is null or kind = $4) "
        f"order by {_ACTIVITY_ORDER[sort]} "
        "offset $2 limit $3",
        user_id, skip, limit, kind, viewer_id,
    )
    return [_activity_row(r) for r in recs]


async def count_user_activity(
    conn, user_id: int, *, kind: str | None = None, viewer_id: int | None = None,
) -> int:
    _check_kind(kind)
    n_posts = 0
    n_comments = 0
    if kind in (None, "post"):
        n_posts = await conn.fetchval(
            f"select count(*) from posts p where p.author_id = $1 and {_post_visible('$2')} and p.topic_id not in (select id from topics where hidden_at is not null)",
            user_id, viewer_id,
        )
    if kind in (None, "comment"):
        n_comments = await conn.fetchval(
            "select count(*) from comments c join posts p on p.id = c.post_id "
            f"where c.author_id = $1 and p.deleted_at is null and {_comment_visible('$2')} and p.topic_id not in (select id from topics where hidden_at is not null)",
            user_id, viewer_id,
        )
    return n_posts + n_comments


_SITE_ACTIVITY_UNION = """
    select
        'post'::text as kind,
        p.id as item_id,
        p.id as post_id,
        p.title as post_title,
        p.topic_id as topic_id,
        t.name as topic_name,
        u.username as author_username,
        (select count(*)::int from post_votes pv where pv.post_id = p.id) as vote_count,
        (select count(*)::int from comments c where c.post_id = p.id and c.deleted_at is null) as post_comment_count,
        p.created_at as created_at,
        p.updated_at as updated_at,
        p.body as body
    from posts p
    join topics t on t.id = p.topic_id
    join users u on u.id = p.author_id
    where p.deleted_at is null and p.topic_id not in (select id from topics where hidden_at is not null)

    union all

    select
        'comment'::text as kind,
        c.id as item_id,
        c.post_id as post_id,
        p.title as post_title,
        p.topic_id as topic_id,
        t.name as topic_name,
        u.username as author_username,
        (select count(*)::int from comment_votes cv where cv.comment_id = c.id) as vote_count,
        (select count(*)::int from comments c2 where c2.post_id = p.id and c2.deleted_at is null) as post_comment_count,
        c.created_at as created_at,
        c.updated_at as updated_at,
        c.body as body
    from comments c
    join posts p on p.id = c.post_id
    join topics t on t.id = p.topic_id
    join users u on u.id = c.author_id
    where c.deleted_at is null and p.deleted_at is null and p.topic_id not in (select id from topics where hidden_at is not null)
"""


def _site_activity_row(rec) -> SiteActivityItem:
    d = dict(rec)
    body = d.pop("body")
    excerpt = body[:_BODY_EXCERPT_LIMIT] + "…" if len(body) > _BODY_EXCERPT_LIMIT else body
    return SiteActivityItem(body_excerpt=excerpt, **d)


async def list_site_activity(conn, *, limit: int = 5) -> list[SiteActivityItem]:
    recs = await conn.fetch(
        f"select * from ({_SITE_ACTIVITY_UNION}) activity "
        "order by created_at desc, item_id desc "
        "limit $1",
        limit,
    )
    return [_site_activity_row(r) for r in recs]

