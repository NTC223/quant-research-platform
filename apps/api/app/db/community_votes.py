from __future__ import annotations


async def vote_post(conn, post_id: int, user_id: int) -> bool:
    row = await conn.fetchval(
        "insert into post_votes (post_id, user_id) values ($1, $2) "
        "on conflict (post_id, user_id) do nothing returning post_id",
        post_id, user_id,
    )
    return row is not None


async def unvote_post(conn, post_id: int, user_id: int) -> bool:
    row = await conn.fetchval(
        "delete from post_votes where post_id = $1 and user_id = $2 returning post_id",
        post_id, user_id,
    )
    return row is not None


async def vote_comment(conn, comment_id: int, user_id: int) -> bool:
    row = await conn.fetchval(
        "insert into comment_votes (comment_id, user_id) values ($1, $2) "
        "on conflict (comment_id, user_id) do nothing returning comment_id",
        comment_id, user_id,
    )
    return row is not None


async def unvote_comment(conn, comment_id: int, user_id: int) -> bool:
    row = await conn.fetchval(
        "delete from comment_votes where comment_id = $1 and user_id = $2 "
        "returning comment_id",
        comment_id, user_id,
    )
    return row is not None
