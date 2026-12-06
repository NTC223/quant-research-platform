import asyncpg
import pytest


@pytest.mark.asyncio
async def test_web_staff_columns(conn):
    rows = await conn.fetch(
        "select column_name from information_schema.columns "
        "where table_schema = 'auth' and table_name = 'web_staff'"
    )
    cols = {r["column_name"] for r in rows}
    assert cols == {"id", "user_id", "role", "granted_by", "granted_at", "revoked_at", "revoked_by"}


@pytest.mark.asyncio
async def test_web_staff_role_check(conn):
    await conn.execute(
        "insert into auth.users (id, username, email) "
        "values (99901, 'test_staff_user', 'staff@example.com') "
        "on conflict (id) do nothing"
    )
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(
            "insert into auth.web_staff (user_id, role) values (99901, 'admin')"
        )


@pytest.mark.asyncio
async def test_audit_columns(conn):
    rows = await conn.fetch(
        "select column_name from information_schema.columns "
        "where table_schema = 'auth' and table_name = 'web_staff_audit'"
    )
    cols = {r["column_name"] for r in rows}
    assert cols == {
        "id", "actor_user_id", "actor_kind", "action", "target_type",
        "target_id", "before", "after", "reason", "created_at",
    }


@pytest.mark.asyncio
async def test_deletion_reason_check(conn):
    await conn.execute(
        "insert into auth.users (id, username, email) "
        "values (99902, 'test_author_user', 'author@example.com') "
        "on conflict (id) do nothing"
    )
    row = await conn.fetchrow(
        "insert into community.posts (topic_id, author_id, title, slug, body) "
        "values ((select id from community.topics limit 1), 99902, 'T', 's', 'B') "
        "returning id"
    )
    post_id = row["id"]
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(
            "update community.posts set deletion_reason = 'rude' where id = $1",
            post_id,
        )


@pytest.mark.asyncio
async def test_comment_deletion_reason_check(conn):
    await conn.execute(
        "insert into auth.users (id, username, email) "
        "values (99903, 'test_commenter', 'c@example.com') "
        "on conflict (id) do nothing"
    )
    row = await conn.fetchrow(
        "insert into community.posts (topic_id, author_id, title, slug, body) "
        "values ((select id from community.topics limit 1), 99903, 'T2', 's2', 'B2') "
        "returning id"
    )
    post_id = row["id"]
    row_comment = await conn.fetchrow(
        "insert into community.comments (post_id, author_id, body) "
        "values ($1, 99903, 'C') returning id",
        post_id,
    )
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(
            "update community.comments set deletion_reason = 'invalid_reason' where id = $1",
            row_comment["id"],
        )


@pytest.mark.asyncio
async def test_web_staff_audit_actor_kind_check(conn):
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(
            "insert into auth.web_staff_audit (actor_kind, action, target_type) "
            "values ('unknown', 'post.remove', 'post')"
        )


@pytest.mark.asyncio
async def test_admin_indexes_exist(conn):
    rows = await conn.fetch(
        "select indexname from pg_indexes "
        "where schemaname in ('research', 'auth', 'community') and indexname in ("
        "  'idx_community_posts_created_at', 'idx_community_comments_created_at',"
        "  'idx_web_staff_audit_created_at', 'idx_web_staff_audit_actor_created_at'"
        ")"
    )
    names = {r["indexname"] for r in rows}
    assert names == {
        "idx_community_posts_created_at",
        "idx_community_comments_created_at",
        "idx_web_staff_audit_created_at",
        "idx_web_staff_audit_actor_created_at",
    }


@pytest.mark.asyncio
async def test_web_staff_has_id_pk_and_term_columns(conn):
    rows = await conn.fetch(
        "select a.attname from pg_index i "
        "join pg_attribute a on a.attrelid = i.indrelid and a.attnum = any(i.indkey) "
        "where i.indrelid = 'auth.web_staff'::regclass and i.indisprimary"
    )
    pk_cols = [r["attname"] for r in rows]
    assert pk_cols == ["id"]

    col_rows = await conn.fetch(
        "select column_name from information_schema.columns "
        "where table_schema = 'auth' and table_name = 'web_staff'"
    )
    cols = {r["column_name"] for r in col_rows}
    assert {"id", "user_id", "role", "granted_by", "granted_at", "revoked_at", "revoked_by"}.issubset(cols)


@pytest.mark.asyncio
async def test_web_staff_one_active_term_per_user(conn):
    user_id = 99904
    await conn.execute(
        "insert into auth.users (id, username, email) "
        "values ($1, 'test_staff_term_user', 'staff_term@example.com') "
        "on conflict (id) do nothing",
        user_id,
    )
    await conn.execute("delete from auth.web_staff where user_id = $1", user_id)

    await conn.execute(
        "insert into auth.web_staff (user_id, role, granted_at, revoked_at) "
        "values ($1, 'moderator', now() - interval '10 days', now() - interval '5 days')",
        user_id,
    )

    await conn.execute(
        "insert into auth.web_staff (user_id, role, granted_at, revoked_at) "
        "values ($1, 'lead', now() - interval '1 day', null)",
        user_id,
    )

    with pytest.raises(asyncpg.UniqueViolationError):
        await conn.execute(
            "insert into auth.web_staff (user_id, role, granted_at, revoked_at) "
            "values ($1, 'moderator', now(), null)",
            user_id,
        )
