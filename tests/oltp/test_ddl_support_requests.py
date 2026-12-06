import pathlib

import asyncpg
import pytest

from app.db import users as users_repo

REQ_COLS = {
    "id", "requester_id", "subject", "description", "help_type", "category", "status",
    "priority", "assignee_id", "created_at", "updated_at",
}
COMMENT_COLS = {"id", "request_id", "author_id", "body", "created_at"}
ATT_COLS = {
    "id", "request_id", "comment_id", "uploader_id", "object_key", "filename",
    "content_type", "size_bytes", "created_at",
}


async def _columns(conn):
    rows = await conn.fetch(
        "select table_name, column_name from information_schema.columns "
        "where table_schema = 'community' and table_name like 'support_request%'"
    )
    out: dict[str, set[str]] = {}
    for r in rows:
        out.setdefault(r["table_name"], set()).add(r["column_name"])
    return out


async def _user(conn, name):
    return await users_repo.create_user(conn, email=f"{name}@example.com", username=name)


@pytest.mark.asyncio
async def test_tables_exist_with_expected_columns(conn):
    cols = await _columns(conn)
    assert cols["support_requests"] == REQ_COLS
    assert cols["support_request_comments"] == COMMENT_COLS
    assert cols["support_request_attachments"] == ATT_COLS


@pytest.mark.asyncio
async def test_new_request_defaults_to_open_without_priority_or_assignee(conn):
    u = await _user(conn, "ddlreq1")
    rec = await conn.fetchrow(
        "insert into support_requests (requester_id, subject, description, help_type, category) "
        "values ($1, 's', 'd', 'bug', 'IQC') returning status, priority, assignee_id",
        u.id,
    )
    assert rec["status"] == "open" and rec["priority"] is None and rec["assignee_id"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("column", "bad"),
    [("status", "closed"), ("help_type", "other"), ("priority", "critical")],
)
async def test_check_constraints_reject_unknown_values(conn, column, bad):
    u = await _user(conn, f"ddlbad_{column}")
    values = {"status": "open", "help_type": "bug", "priority": None}
    values[column] = bad
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(
            "insert into support_requests (requester_id, subject, description, help_type, category, "
            "status, priority) values ($1, 's', 'd', $2, 'IQC', $3, $4)",
            u.id, values["help_type"], values["status"], values["priority"],
        )


@pytest.mark.asyncio
async def test_attachment_comment_id_is_nullable(conn):
    u = await _user(conn, "ddlatt1")
    rid = await conn.fetchval(
        "insert into support_requests (requester_id, subject, description, help_type, category) "
        "values ($1, 's', 'd', 'bug', 'IQC') returning id", u.id)
    await conn.execute(
        "insert into support_request_attachments (request_id, comment_id, uploader_id, object_key, "
        "filename, content_type, size_bytes) values ($1, null, $2, 'k.png', 'a.png', 'image/png', 3)",
        rid, u.id,
    )
    assert await conn.fetchval("select count(*) from support_request_attachments") == 1


@pytest.mark.asyncio
async def test_subject_is_limited_to_255_characters(conn):
    u = await _user(conn, "ddlsubj")
    ok = "insert into support_requests (requester_id, subject, description, help_type, category) " \
         "values ($1, repeat('x', $2), 'd', 'bug', 'IQC')"
    await conn.execute(ok, u.id, 255)
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(ok, u.id, 256)
