import pytest

from app.db import community_comments as comments_repo
from app.db import community_moderation as mod_repo
from app.db import community_posts as posts_repo
from app.db import community_topics as topics_repo
from app.db import users as users_repo


async def _user(conn, name: str):
    return await users_repo.create_user(
        conn,
        email=f"{name}@example.com",
        username=name,
    )


async def _topic_id(conn) -> int:
    topics = await topics_repo.list_topics(conn)
    return topics[0].id


@pytest.mark.asyncio
async def test_queue_lists_posts_and_comments_newest_first(conn):
    topic_id = await _topic_id(conn)
    u = await _user(conn, "q_author")
    post = await posts_repo.create_post(
        conn, topic_id=topic_id, author_id=u.id, title="Post in queue", body="Nội dung bài viết"
    )
    c1 = await comments_repo.create_comment(
        conn, post_id=post.id, author_id=u.id, body="Bình luận 1"
    )
    c2 = await comments_repo.create_comment(
        conn, post_id=post.id, author_id=u.id, body="Bình luận 2"
    )

    await conn.execute("UPDATE posts SET created_at = '2026-10-30 01:00:00+00' WHERE id = $1", post.id)
    await conn.execute("UPDATE comments SET created_at = '2026-10-30 02:00:00+00' WHERE id = $1", c1.id)
    await conn.execute("UPDATE comments SET created_at = '2026-10-30 03:00:00+00' WHERE id = $1", c2.id)

    items = await mod_repo.list_queue(conn, kind="all", skip=0, limit=10)
    assert len(items) == 3
    assert items[0].kind == "comment"
    assert items[0].id == c2.id
    assert items[0].excerpt == "Bình luận 2"
    assert items[1].kind == "comment"
    assert items[1].id == c1.id
    assert items[2].kind == "post"
    assert items[2].id == post.id

    total = await mod_repo.count_queue(conn, kind="all")
    assert total == 3


@pytest.mark.asyncio
async def test_queue_hides_removed_and_comments_of_removed_post(conn):
    topic_id = await _topic_id(conn)
    u = await _user(conn, "q_author2")
    mod = await _user(conn, "q_mod2")

    p1 = await posts_repo.create_post(
        conn, topic_id=topic_id, author_id=u.id, title="Post 1", body="P1"
    )
    await comments_repo.create_comment(
        conn, post_id=p1.id, author_id=u.id, body="C1 on P1"
    )

    p2 = await posts_repo.create_post(
        conn, topic_id=topic_id, author_id=u.id, title="Post 2", body="P2"
    )
    c2 = await comments_repo.create_comment(
        conn, post_id=p2.id, author_id=u.id, body="C2 on P2"
    )

    await mod_repo.remove_post(conn, p1.id, by=mod.id, reason="spam", note=None)
    await mod_repo.remove_comment(conn, c2.id, by=mod.id, reason="inappropriate", note=None)

    items = await mod_repo.list_queue(conn, kind="all")
    assert len(items) == 1
    assert items[0].kind == "post"
    assert items[0].id == p2.id

    total = await mod_repo.count_queue(conn, kind="all")
    assert total == 1


@pytest.mark.asyncio
async def test_remove_post_sets_columns_and_decrements_topic(conn):
    topic_id = await _topic_id(conn)
    u = await _user(conn, "rm_author")
    mod = await _user(conn, "rm_staff")

    post = await posts_repo.create_post(
        conn, topic_id=topic_id, author_id=u.id, title="Spam post", body="Buy coins"
    )
    topic_before = await topics_repo.get_topic(conn, topic_id)
    count_before = topic_before.post_count

    snapshot = await mod_repo.remove_post(
        conn, post.id, by=mod.id, reason="spam", note="Quảng cáo rác"
    )
    assert snapshot["id"] == post.id
    assert snapshot["title"] == "Spam post"

    row = await conn.fetchrow(
        "SELECT deleted_at, deleted_by, deletion_reason, deletion_note FROM posts WHERE id = $1",
        post.id,
    )
    assert row["deleted_at"] is not None
    assert row["deleted_by"] == mod.id
    assert row["deletion_reason"] == "spam"
    assert row["deletion_note"] == "Quảng cáo rác"

    topic_after = await topics_repo.get_topic(conn, topic_id)
    assert topic_after.post_count == count_before - 1


@pytest.mark.asyncio
async def test_remove_twice_conflicts(conn):
    topic_id = await _topic_id(conn)
    u = await _user(conn, "conf_author")
    mod = await _user(conn, "conf_staff")

    post = await posts_repo.create_post(
        conn, topic_id=topic_id, author_id=u.id, title="Double remove post", body="Body"
    )
    await mod_repo.remove_post(conn, post.id, by=mod.id, reason="spam")
    with pytest.raises(mod_repo.Conflict):
        await mod_repo.remove_post(conn, post.id, by=mod.id, reason="spam")

    comment = await comments_repo.create_comment(
        conn, post_id=post.id, author_id=u.id, body="Double remove comment"
    )
    await mod_repo.remove_comment(conn, comment.id, by=mod.id, reason="harassment")
    with pytest.raises(mod_repo.Conflict):
        await mod_repo.remove_comment(conn, comment.id, by=mod.id, reason="harassment")


@pytest.mark.asyncio
async def test_restore_self_deleted_post_conflicts(conn):
    topic_id = await _topic_id(conn)
    u = await _user(conn, "self_del_author")

    post = await posts_repo.create_post(
        conn, topic_id=topic_id, author_id=u.id, title="Self delete post", body="Body"
    )
    await posts_repo.delete_post(conn, post.id, deleted_by=u.id)

    with pytest.raises(mod_repo.Conflict):
        await mod_repo.restore_post(conn, post.id)


@pytest.mark.asyncio
async def test_counts_after_remove_restore_sequence(conn):
    topic_id = await _topic_id(conn)
    author = await _user(conn, "seq_author")
    staff = await _user(conn, "seq_staff")

    topic_orig = await topics_repo.get_topic(conn, topic_id)
    initial_post_count = topic_orig.post_count

    post = await posts_repo.create_post(
        conn, topic_id=topic_id, author_id=author.id, title="Post seq", body="B"
    )
    assert (await topics_repo.get_topic(conn, topic_id)).post_count == initial_post_count + 1

    c1 = await comments_repo.create_comment(conn, post_id=post.id, author_id=author.id, body="C1")
    c2 = await comments_repo.create_comment(conn, post_id=post.id, author_id=author.id, body="C2")
    c3 = await comments_repo.create_comment(conn, post_id=post.id, author_id=author.id, body="C3")

    p = await posts_repo.get_post(conn, post.id, author.id)
    assert p.comment_count == 3

    await mod_repo.remove_comment(conn, c1.id, by=staff.id, reason="spam")
    p = await posts_repo.get_post(conn, post.id, author.id)
    assert p.comment_count == 2

    await mod_repo.remove_post(conn, post.id, by=staff.id, reason="spam")
    assert (await topics_repo.get_topic(conn, topic_id)).post_count == initial_post_count

    await mod_repo.restore_post(conn, post.id)
    assert (await topics_repo.get_topic(conn, topic_id)).post_count == initial_post_count + 1
    p = await posts_repo.get_post(conn, post.id, author.id)
    assert p.comment_count == 2

    await mod_repo.restore_comment(conn, c1.id)
    p = await posts_repo.get_post(conn, post.id, author.id)
    assert p.comment_count == 3


@pytest.mark.asyncio
async def test_list_removed_excludes_self_deleted(conn):
    topic_id = await _topic_id(conn)
    author = await _user(conn, "rem_author")
    staff = await _user(conn, "rem_staff")

    p_staff = await posts_repo.create_post(
        conn, topic_id=topic_id, author_id=author.id, title="By Staff", body="Staff removed body"
    )
    await mod_repo.remove_post(conn, p_staff.id, by=staff.id, reason="spam", note="rác")

    p_self = await posts_repo.create_post(
        conn, topic_id=topic_id, author_id=author.id, title="By Self", body="Self deleted body"
    )
    await posts_repo.delete_post(conn, p_self.id, deleted_by=author.id)

    removed = await mod_repo.list_removed(conn, kind="all")
    removed_ids = [item.id for item in removed if item.kind == "post"]
    assert p_staff.id in removed_ids
    assert p_self.id not in removed_ids

    staff_item = next(item for item in removed if item.kind == "post" and item.id == p_staff.id)
    assert staff_item.body == "Staff removed body"
    assert staff_item.reason == "spam"
    assert staff_item.note == "rác"
    assert staff_item.removed_by == staff.id
    assert staff_item.removed_by_username == staff.username


@pytest.mark.asyncio
async def test_remove_post_when_row_changed_underneath_conflicts(conn):
    topic_id = await _topic_id(conn)
    u = await _user(conn, "race_author")
    mod = await _user(conn, "race_staff")

    post = await posts_repo.create_post(
        conn, topic_id=topic_id, author_id=u.id, title="Race post", body="Body"
    )
    topic_before = await topics_repo.get_topic(conn, topic_id)
    count_before = topic_before.post_count

    class InterceptingConn:
        def __init__(self, real_conn):
            self._real = real_conn

        async def fetchrow(self, query, *args):
            res = await self._real.fetchrow(query, *args)
            if isinstance(query, str) and "from posts where id = $1" in query and args == (post.id,):
                await self._real.execute(
                    "UPDATE posts SET deleted_at = now(), deletion_reason = 'spam' WHERE id = $1",
                    post.id,
                )
            return res

        def __getattr__(self, name):
            return getattr(self._real, name)

    proxy_conn = InterceptingConn(conn)

    with pytest.raises(mod_repo.Conflict):
        await mod_repo.remove_post(proxy_conn, post.id, by=mod.id, reason="harassment")

    topic_after = await topics_repo.get_topic(conn, topic_id)
    assert topic_after.post_count == count_before - 1


@pytest.mark.asyncio
async def test_restore_comment_parent_post_deleted_raises_conflict(conn):
    topic_id = await _topic_id(conn)
    u = await _user(conn, "par_author")
    mod = await _user(conn, "par_staff")

    p1 = await posts_repo.create_post(
        conn, topic_id=topic_id, author_id=u.id, title="P1 Staff Removed", body="Body 1"
    )
    c1 = await comments_repo.create_comment(
        conn, post_id=p1.id, author_id=u.id, body="Comment 1"
    )
    await mod_repo.remove_comment(conn, c1.id, by=mod.id, reason="spam")
    await mod_repo.remove_post(conn, p1.id, by=mod.id, reason="spam")

    with pytest.raises(mod_repo.Conflict) as exc_info:
        await mod_repo.restore_comment(conn, c1.id)
    assert str(exc_info.value) == "Parent post is deleted"

    p2 = await posts_repo.create_post(
        conn, topic_id=topic_id, author_id=u.id, title="P2 Self Deleted", body="Body 2"
    )
    c2 = await comments_repo.create_comment(
        conn, post_id=p2.id, author_id=u.id, body="Comment 2"
    )
    await mod_repo.remove_comment(conn, c2.id, by=mod.id, reason="spam")
    await posts_repo.delete_post(conn, p2.id, deleted_by=u.id)

    with pytest.raises(mod_repo.Conflict) as exc_info2:
        await mod_repo.restore_comment(conn, c2.id)
    assert str(exc_info2.value) == "Parent post is deleted"

