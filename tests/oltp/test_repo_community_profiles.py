import pytest

from app.db import community_comments as comments_repo
from app.db import community_posts as posts_repo
from app.db import community_profiles as repo
from app.db import community_topics as topics_repo
from app.db import community_votes as votes_repo
from app.db import users as users_repo


async def _user(conn, name):
    return await users_repo.create_user(
        conn, email=f"{name}@example.com", username=name,
    )


async def _topic_id(conn):
    topics = await topics_repo.list_topics(conn)
    return topics[0].id


@pytest.mark.asyncio
async def test_get_profile_stats_counts_posts_comments_votes(conn):
    topic_id = await _topic_id(conn)
    author = await _user(conn, "profauthor1")
    other = await _user(conn, "profother1")

    post = await posts_repo.create_post(conn, topic_id=topic_id, author_id=author.id, title="Bai 1", body="noi dung 1")
    await comments_repo.create_comment(conn, post_id=post.id, author_id=author.id, body="binh luan cua toi")
    await votes_repo.vote_post(conn, post.id, author.id)

    stats = await repo.get_profile_stats(conn, author.id)
    assert stats.post_count == 1
    assert stats.comment_count == 1
    assert stats.vote_count == 1
    assert stats.last_activity_at is not None

    empty_stats = await repo.get_profile_stats(conn, other.id)
    assert empty_stats.post_count == 0
    assert empty_stats.comment_count == 0
    assert empty_stats.vote_count == 0
    assert empty_stats.last_activity_at is None


@pytest.mark.asyncio
async def test_get_profile_stats_excludes_comments_on_deleted_posts(conn):
    topic_id = await _topic_id(conn)
    author = await _user(conn, "profauthor5")
    post = await posts_repo.create_post(conn, topic_id=topic_id, author_id=author.id, title="Se bi xoa", body="x")
    await comments_repo.create_comment(conn, post_id=post.id, author_id=author.id, body="binh luan tren bai se bi xoa")

    await posts_repo.delete_post(conn, post.id, deleted_by=author.id)

    stats = await repo.get_profile_stats(conn, author.id)
    assert stats.post_count == 0
    assert stats.comment_count == 0

    items = await repo.list_user_activity(conn, author.id, skip=0, limit=20)
    assert items == []


@pytest.mark.asyncio
async def test_list_user_activity_merges_posts_and_comments_newest_first(conn):
    topic_id = await _topic_id(conn)
    author = await _user(conn, "profauthor2")

    post = await posts_repo.create_post(conn, topic_id=topic_id, author_id=author.id, title="Bai hai", body="x")
    await conn.execute(
        "update posts set created_at = created_at - interval '1 minute' where id = $1",
        post.id,
    )
    comment = await comments_repo.create_comment(conn, post_id=post.id, author_id=author.id, body="binh luan hai")

    items = await repo.list_user_activity(conn, author.id, skip=0, limit=20)
    assert [i.kind for i in items] == ["comment", "post"]
    assert items[0].item_id == comment.id
    assert items[0].post_id == post.id
    assert items[0].topic_name == "General Discussion"
    assert items[1].item_id == post.id


@pytest.mark.asyncio
async def test_list_user_activity_exposes_post_comment_count(conn):
    topic_id = await _topic_id(conn)
    author = await _user(conn, "profauthor4")
    other = await _user(conn, "profcommenter4")

    post = await posts_repo.create_post(conn, topic_id=topic_id, author_id=author.id, title="Bai co cmt", body="x")
    await comments_repo.create_comment(conn, post_id=post.id, author_id=other.id, body="c1")
    await comments_repo.create_comment(conn, post_id=post.id, author_id=other.id, body="c2")
    empty = await posts_repo.create_post(conn, topic_id=topic_id, author_id=author.id, title="Bai khong cmt", body="y")
    await conn.execute(
        "update posts set created_at = created_at - interval '1 minute' where id = $1",
        empty.id,
    )

    items = await repo.list_user_activity(conn, author.id, skip=0, limit=20)
    by_id = {i.item_id: i for i in items}
    assert by_id[post.id].post_comment_count == 2
    assert by_id[empty.id].post_comment_count == 0


@pytest.mark.asyncio
async def test_list_user_activity_comment_rows_carry_parent_post_comment_count(conn):
    topic_id = await _topic_id(conn)
    author = await _user(conn, "profauthor5")
    post = await posts_repo.create_post(conn, topic_id=topic_id, author_id=author.id, title="Bai cha", body="x")
    await comments_repo.create_comment(conn, post_id=post.id, author_id=author.id, body="c1")

    items = await repo.list_user_activity(conn, author.id, skip=0, limit=20)
    comment_row = next(i for i in items if i.kind == "comment")
    assert comment_row.post_comment_count == 1


@pytest.mark.asyncio
async def test_list_user_activity_truncates_long_body(conn):
    topic_id = await _topic_id(conn)
    author = await _user(conn, "profauthor3")
    long_body = "a" * 250
    await posts_repo.create_post(conn, topic_id=topic_id, author_id=author.id, title="Bai dai", body=long_body)

    items = await repo.list_user_activity(conn, author.id, skip=0, limit=20)
    assert len(items) == 1
    assert items[0].body_excerpt.endswith("…")
    assert len(items[0].body_excerpt) == 201


@pytest.mark.asyncio
async def test_count_user_activity(conn):
    topic_id = await _topic_id(conn)
    author = await _user(conn, "profauthor4")
    post = await posts_repo.create_post(conn, topic_id=topic_id, author_id=author.id, title="Bai bon", body="x")
    await comments_repo.create_comment(conn, post_id=post.id, author_id=author.id, body="c1")

    total = await repo.count_user_activity(conn, author.id)
    assert total == 2


@pytest.mark.asyncio
async def test_list_site_activity_includes_posts_from_multiple_authors(conn):
    topic_id = await _topic_id(conn)
    author_a = await _user(conn, "siteactivitya")
    author_b = await _user(conn, "siteactivityb")

    await posts_repo.create_post(conn, topic_id=topic_id, author_id=author_a.id, title="Bai A", body="noi dung a")
    await posts_repo.create_post(conn, topic_id=topic_id, author_id=author_b.id, title="Bai B", body="noi dung b")

    items = await repo.list_site_activity(conn, limit=10)
    usernames = {item.author_username for item in items}
    assert "siteactivitya" in usernames
    assert "siteactivityb" in usernames


@pytest.mark.asyncio
async def test_list_site_activity_respects_limit_and_orders_newest_first(conn):
    topic_id = await _topic_id(conn)
    author = await _user(conn, "siteactivitylimit")

    p1 = await posts_repo.create_post(conn, topic_id=topic_id, author_id=author.id, title="Bai 1", body="1")
    await conn.execute("update posts set created_at = created_at - interval '2 minutes' where id = $1", p1.id)
    p2 = await posts_repo.create_post(conn, topic_id=topic_id, author_id=author.id, title="Bai 2", body="2")
    await conn.execute("update posts set created_at = created_at - interval '1 minute' where id = $1", p2.id)
    p3 = await posts_repo.create_post(conn, topic_id=topic_id, author_id=author.id, title="Bai 3", body="3")

    items = await repo.list_site_activity(conn, limit=2)
    assert len(items) == 2
    assert items[0].post_title == "Bai 3"
    assert items[1].post_title == "Bai 2"


async def _two_posts_and_comment(conn, author):
    topic_id = await _topic_id(conn)
    a = await posts_repo.create_post(conn, topic_id=topic_id, author_id=author.id, title="A", body="a")
    b = await posts_repo.create_post(conn, topic_id=topic_id, author_id=author.id, title="B", body="b")
    other = await _user(conn, f"{author.username}_o")
    c1 = await comments_repo.create_comment(conn, post_id=b.id, author_id=other.id, body="c1")
    c2 = await comments_repo.create_comment(conn, post_id=b.id, author_id=other.id, body="c2")
    mine = await comments_repo.create_comment(conn, post_id=a.id, author_id=author.id, body="cmt cua toi")
    for i in range(5):
        v = await _user(conn, f"v_a_{author.username}_{i}")
        await votes_repo.vote_post(conn, a.id, v.id)
    v_b = await _user(conn, f"v_b_{author.username}")
    await votes_repo.vote_post(conn, b.id, v_b.id)
    await conn.execute("update posts set created_at = now() - interval '2 hours' where id = $1", a.id)
    await conn.execute("update comments set created_at = now() - interval '10 minutes' where id = $1", mine.id)
    await conn.execute("update posts set created_at = now() - interval '1 hour' where id = $1", b.id)
    await conn.execute("update comments set created_at = now() - interval '30 minutes' where id = $1", c1.id)
    await conn.execute("update comments set created_at = now() - interval '30 minutes' where id = $1", c2.id)
    return a, b, mine


@pytest.mark.asyncio
async def test_list_user_activity_filters_by_kind_and_counts_match(conn):
    author = await _user(conn, "kindauthor")
    a, b, mine = await _two_posts_and_comment(conn, author)

    posts = await repo.list_user_activity(conn, author.id, kind="post")
    comments = await repo.list_user_activity(conn, author.id, kind="comment")
    assert {i.item_id for i in posts} == {a.id, b.id} and all(i.kind == "post" for i in posts)
    assert [i.item_id for i in comments] == [mine.id]
    assert await repo.count_user_activity(conn, author.id, kind="post") == 2
    assert await repo.count_user_activity(conn, author.id, kind="comment") == 1
    assert await repo.count_user_activity(conn, author.id) == 3


@pytest.mark.asyncio
async def test_list_user_activity_sort_newest_recent_votes_comments(conn):
    author = await _user(conn, "sortauthor")
    a, b, _ = await _two_posts_and_comment(conn, author)

    async def order(sort):
        items = await repo.list_user_activity(conn, author.id, kind="post", sort=sort)
        return [i.item_id for i in items]

    assert await order("newest") == [b.id, a.id]
    assert await order("recent") == [a.id, b.id]
    assert await order("votes") == [a.id, b.id]
    assert await order("comments") == [b.id, a.id]


@pytest.mark.asyncio
async def test_list_user_activity_recent_for_comments_uses_updated_at(conn):
    topic_id = await _topic_id(conn)
    author = await _user(conn, "recentcmt")
    post = await posts_repo.create_post(conn, topic_id=topic_id, author_id=author.id, title="P", body="p")
    old = await comments_repo.create_comment(conn, post_id=post.id, author_id=author.id, body="cu")
    new = await comments_repo.create_comment(conn, post_id=post.id, author_id=author.id, body="moi")
    await conn.execute("update comments set created_at = now() - interval '2 hours', updated_at = now() where id = $1", old.id)
    await conn.execute("update comments set created_at = now() - interval '1 hour', updated_at = now() - interval '1 hour' where id = $1", new.id)

    recent = await repo.list_user_activity(conn, author.id, kind="comment", sort="recent")
    newest = await repo.list_user_activity(conn, author.id, kind="comment", sort="newest")
    assert [i.item_id for i in recent] == [old.id, new.id]
    assert [i.item_id for i in newest] == [new.id, old.id]


@pytest.mark.asyncio
async def test_list_user_activity_rejects_unknown_sort(conn):
    author = await _user(conn, "badsort")
    with pytest.raises(ValueError):
        await repo.list_user_activity(conn, author.id, sort="id; drop table users")


@pytest.mark.asyncio
async def test_list_user_activity_excerpt_is_plain_text_even_when_cut_mid_markdown(conn):
    topic_id = await _topic_id(conn)
    author = await _user(conn, "plainexc")
    body = "Xin chào **cả nhà** [link](https://x.test/y) " + "![](https://support.example.com/" + "a" * 300 + ".png) cuối"
    await posts_repo.create_post(conn, topic_id=topic_id, author_id=author.id, title="Md", body=body)

    items = await repo.list_user_activity(conn, author.id)
    assert items[0].body_excerpt == "Xin chào cả nhà link cuối"


async def _staff_remove(conn, table, item_id, reason="spam", note=None):
    await conn.execute(
        f"update {table} set deleted_at = now(), deletion_reason = $2, deletion_note = $3 where id = $1",
        item_id, reason, note,
    )


@pytest.mark.asyncio
async def test_activity_shows_staff_removed_items_only_to_their_author(conn):
    topic_id = await _topic_id(conn)
    author = await _user(conn, "profremoved1")
    other = await _user(conn, "profremoved2")
    keep = await posts_repo.create_post(conn, topic_id=topic_id, author_id=author.id, title="Con", body="giu")
    gone = await posts_repo.create_post(conn, topic_id=topic_id, author_id=author.id, title="Bi go", body="spam spam")
    c = await comments_repo.create_comment(conn, post_id=keep.id, author_id=author.id, body="binh luan vi pham")
    await _staff_remove(conn, "posts", gone.id, "spam", "quang cao")
    await _staff_remove(conn, "comments", c.id, "harassment")

    mine = await repo.list_user_activity(conn, author.id, viewer_id=author.id)
    by_id = {(i.kind, i.item_id): i for i in mine}
    assert by_id[("post", gone.id)].removal_reason == "spam"
    assert by_id[("post", gone.id)].removal_note == "quang cao"
    assert by_id[("post", gone.id)].body_excerpt == ""
    assert by_id[("comment", c.id)].removal_reason == "harassment"
    assert by_id[("comment", c.id)].body_excerpt == ""
    assert by_id[("post", keep.id)].removal_reason is None
    assert await repo.count_user_activity(conn, author.id, viewer_id=author.id) == 3

    for viewer in (other.id, None):
        seen = await repo.list_user_activity(conn, author.id, viewer_id=viewer)
        assert [(i.kind, i.item_id) for i in seen] == [("post", keep.id)]
        assert await repo.count_user_activity(conn, author.id, viewer_id=viewer) == 1


@pytest.mark.asyncio
async def test_activity_never_shows_items_the_author_deleted_themselves(conn):
    topic_id = await _topic_id(conn)
    author = await _user(conn, "profremoved3")
    post = await posts_repo.create_post(conn, topic_id=topic_id, author_id=author.id, title="Tu xoa", body="x")
    await posts_repo.delete_post(conn, post.id, deleted_by=author.id)
    assert await repo.list_user_activity(conn, author.id, viewer_id=author.id) == []
    assert await repo.count_user_activity(conn, author.id, viewer_id=author.id) == 0
