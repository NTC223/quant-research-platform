from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(slots=True)
class RequestRow:
    id: int
    requester_id: int
    requester_username: str
    requester_email: str
    requester_name: str
    subject: str
    description: str
    help_type: str
    category: str
    status: str
    priority: str | None
    assignee_id: int | None
    assignee_username: str | None
    created_at: datetime
    updated_at: datetime
    last_activity_at: datetime


@dataclass(slots=True)
class CommentRow:
    id: int
    request_id: int
    author_id: int
    author_username: str
    author_name: str
    author_is_staff: bool
    body: str
    created_at: datetime


@dataclass(slots=True)
class AttachmentRow:
    id: int
    request_id: int
    comment_id: int | None
    uploader_id: int
    object_key: str
    filename: str
    content_type: str
    size_bytes: int
    created_at: datetime


_REQUEST_SELECT = (
    "select "
    "  r.id, "
    "  r.requester_id, "
    "  u.username as requester_username, "
    "  u.email as requester_email, "
    "  coalesce(nullif(case when pr.show_name then nullif(trim(concat_ws(' ', pr.first_name, pr.last_name)), '') end, ''), u.username) as requester_name, "
    "  r.subject, "
    "  r.description, "
    "  r.help_type, "
    "  r.category, "
    "  r.status, "
    "  r.priority, "
    "  r.assignee_id, "
    "  a.username as assignee_username, "
    "  r.created_at, "
    "  r.updated_at, "
    "  greatest(r.created_at, (select max(c.created_at) from support_request_comments c where c.request_id = r.id)) as last_activity_at "
    "from support_requests r "
    "join users u on u.id = r.requester_id "
    "left join auth.user_profiles pr on pr.user_id = u.id "
    "left join users a on a.id = r.assignee_id"
)


def _like_pattern(q: str) -> str:
    return q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def create_request(
    conn,
    *,
    requester_id: int,
    help_type: str,
    category: str,
    subject: str,
    description: str,
) -> RequestRow:
    rec = await conn.fetchrow(
        "insert into support_requests (requester_id, help_type, category, subject, description) "
        "values ($1, $2, $3, $4, $5) "
        "returning id",
        requester_id, help_type, category, subject, description,
    )
    row = await get_request(conn, rec["id"])
    if row is None:
        raise RuntimeError("Không tìm thấy request vừa tạo")
    return row


async def get_request(conn, request_id: int) -> RequestRow | None:
    rec = await conn.fetchrow(
        f"{_REQUEST_SELECT} where r.id = $1",
        request_id,
    )
    return RequestRow(**rec) if rec else None


async def list_requests_by_requester(
    conn,
    *,
    requester_id: int,
    status: str | None = None,
    q: str | None = None,
    skip: int = 0,
    limit: int = 20,
) -> list[RequestRow]:
    conditions = ["r.requester_id = $1"]
    params: list[object] = [requester_id]

    if status:
        params.append(status)
        conditions.append(f"r.status = ${len(params)}")

    if q:
        escaped_q = _like_pattern(q)
        params.append(escaped_q)
        conditions.append(f"r.subject ilike '%' || ${len(params)} || '%' escape '\\'")

    params.append(skip)
    skip_param = len(params)
    params.append(limit)
    limit_param = len(params)

    where_sql = " and ".join(conditions)
    sql = (
        f"{_REQUEST_SELECT} "
        f"where {where_sql} "
        f"order by last_activity_at desc, r.id desc "
        f"offset ${skip_param} limit ${limit_param}"
    )
    recs = await conn.fetch(sql, *params)
    return [RequestRow(**rec) for rec in recs]


async def count_requests_by_requester(
    conn,
    *,
    requester_id: int,
    status: str | None = None,
    q: str | None = None,
) -> int:
    conditions = ["r.requester_id = $1"]
    params: list[object] = [requester_id]

    if status:
        params.append(status)
        conditions.append(f"r.status = ${len(params)}")

    if q:
        escaped_q = _like_pattern(q)
        params.append(escaped_q)
        conditions.append(f"r.subject ilike '%' || ${len(params)} || '%' escape '\\'")

    where_sql = " and ".join(conditions)
    sql = f"select count(*) from support_requests r where {where_sql}"
    return await conn.fetchval(sql, *params)


async def is_staff(conn, user_id: int) -> bool:
    return bool(await conn.fetchval(
        "select exists(select 1 from auth.web_staff where user_id = $1 and revoked_at is null)",
        user_id,
    ))


async def add_comment(
    conn,
    *,
    request_id: int,
    author_id: int,
    body: str,
    status: str | None = None,
) -> CommentRow:
    req = await conn.fetchrow(
        "select requester_id from support_requests where id = $1",
        request_id,
    )
    if req is None:
        raise ValueError(f"Request #{request_id} không tồn tại")

    is_staff_user = await is_staff(conn, author_id)
    is_staff_comment = bool(is_staff_user and author_id != req["requester_id"])

    if not is_staff_comment:
        new_status = "open"
        assign_to = None
    else:
        new_status = status or "awaiting_reply"
        assign_to = author_id

    await conn.execute(
        "update support_requests "
        "set status = $2, assignee_id = coalesce(assignee_id, $3::bigint), "
        "    updated_at = now() "
        "where id = $1",
        request_id, new_status, assign_to,
    )

    rec = await conn.fetchrow(
        "with ins as ("
        "  insert into support_request_comments (request_id, author_id, body) "
        "  values ($1, $2, $3) returning id, created_at, request_id, author_id, body"
        ") "
        "select "
        "  ins.id, "
        "  ins.request_id, "
        "  ins.author_id, "
        "  ins.body, "
        "  ins.created_at, "
        "  u.username as author_username, "
        "  coalesce(nullif(case when pr.show_name then nullif(trim(concat_ws(' ', pr.first_name, pr.last_name)), '') end, ''), u.username) as author_name "
        "from ins "
        "join users u on u.id = ins.author_id "
        "left join auth.user_profiles pr on pr.user_id = u.id",
        request_id, author_id, body,
    )
    return CommentRow(
        id=rec["id"],
        request_id=rec["request_id"],
        author_id=rec["author_id"],
        author_username=rec["author_username"],
        author_name=rec["author_name"],
        author_is_staff=is_staff_comment,
        body=rec["body"],
        created_at=rec["created_at"],
    )


async def list_comments(conn, request_id: int) -> list[CommentRow]:
    recs = await conn.fetch(
        "select "
        "  c.id, "
        "  c.request_id, "
        "  c.author_id, "
        "  u.username as author_username, "
        "  coalesce(nullif(case when pr.show_name then nullif(trim(concat_ws(' ', pr.first_name, pr.last_name)), '') end, ''), u.username) as author_name, "
        "  (exists(select 1 from auth.web_staff s where s.user_id = c.author_id and s.revoked_at is null) and c.author_id <> r.requester_id) as author_is_staff, "
        "  c.body, "
        "  c.created_at "
        "from support_request_comments c "
        "join support_requests r on r.id = c.request_id "
        "join users u on u.id = c.author_id "
        "left join auth.user_profiles pr on pr.user_id = u.id "
        "where c.request_id = $1 "
        "order by c.created_at asc, c.id asc",
        request_id,
    )
    return [CommentRow(**rec) for rec in recs]


async def add_attachment(
    conn,
    *,
    request_id: int,
    comment_id: int | None,
    uploader_id: int,
    object_key: str,
    filename: str,
    content_type: str,
    size_bytes: int,
) -> AttachmentRow:
    rec = await conn.fetchrow(
        "insert into support_request_attachments ("
        "  request_id, comment_id, uploader_id, object_key, filename, content_type, size_bytes"
        ") values ($1, $2, $3, $4, $5, $6, $7) "
        "returning id, created_at",
        request_id, comment_id, uploader_id, object_key, filename, content_type, size_bytes,
    )
    return AttachmentRow(
        id=rec["id"],
        request_id=request_id,
        comment_id=comment_id,
        uploader_id=uploader_id,
        object_key=object_key,
        filename=filename,
        content_type=content_type,
        size_bytes=size_bytes,
        created_at=rec["created_at"],
    )


async def list_attachments(conn, request_id: int) -> list[AttachmentRow]:
    recs = await conn.fetch(
        "select id, request_id, comment_id, uploader_id, object_key, filename, content_type, size_bytes, created_at "
        "from support_request_attachments "
        "where request_id = $1 "
        "order by id asc",
        request_id,
    )
    return [AttachmentRow(**rec) for rec in recs]


async def get_attachment(conn, attachment_id: int) -> AttachmentRow | None:
    rec = await conn.fetchrow(
        "select id, request_id, comment_id, uploader_id, object_key, filename, content_type, size_bytes, created_at "
        "from support_request_attachments "
        "where id = $1",
        attachment_id,
    )
    return AttachmentRow(**rec) if rec else None


def _all_filters(status: str | None, q: str | None, assignee: str | None, viewer_id: int | None):
    conditions: list[str] = []
    params: list[object] = []
    if status:
        params.append(status)
        conditions.append(f"r.status = ${len(params)}")
    if q:
        params.append(_like_pattern(q))
        conditions.append(f"r.subject ilike '%' || ${len(params)} || '%' escape '\\'")
    if assignee == "me" and viewer_id is not None:
        params.append(viewer_id)
        conditions.append(f"r.assignee_id = ${len(params)}")
    elif assignee == "unassigned":
        conditions.append("r.assignee_id is null")
    return (" and ".join(conditions) or "true"), params


async def list_requests_all(
    conn,
    *,
    status: str | None = None,
    q: str | None = None,
    assignee: str | None = None,
    viewer_id: int | None = None,
    skip: int = 0,
    limit: int = 20,
) -> list[RequestRow]:
    where_sql, params = _all_filters(status, q, assignee, viewer_id)
    params += [skip, limit]
    sql = (
        f"{_REQUEST_SELECT} where {where_sql} "
        f"order by last_activity_at desc, r.id desc "
        f"offset ${len(params) - 1} limit ${len(params)}"
    )
    return [RequestRow(**rec) for rec in await conn.fetch(sql, *params)]


async def count_requests_all(
    conn,
    *,
    status: str | None = None,
    q: str | None = None,
    assignee: str | None = None,
    viewer_id: int | None = None,
) -> int:
    where_sql, params = _all_filters(status, q, assignee, viewer_id)
    return await conn.fetchval(f"select count(*) from support_requests r where {where_sql}", *params)


async def count_by_status(conn) -> dict[str, int]:
    recs = await conn.fetch("select status, count(*)::int as n from support_requests group by status")
    return {r["status"]: r["n"] for r in recs}


async def set_status(conn, request_id: int, status: str, assign_to: int | None = None) -> str | None:
    old = await conn.fetchval("select status from support_requests where id = $1 for update", request_id)
    if old is None:
        return None
    await conn.execute(
        "update support_requests set status = $2, assignee_id = coalesce(assignee_id, $3::bigint), "
        "updated_at = now() where id = $1",
        request_id, status, assign_to,
    )
    return old
