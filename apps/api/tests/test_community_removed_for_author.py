import pytest
from httpx import AsyncClient

from app.db import community_moderation as mod_repo
from app.db import community_posts as posts_repo
from app.db import community_topics as topics_repo


async def _get_topic_slug(client: AsyncClient) -> str:
    res = await client.get("/api/v1/community/topics")
    assert res.status_code == 200
    topic = res.json()["items"][0]
    return f"{topic['id']}-{topic['slug']}"


@pytest.mark.asyncio
async def test_author_list_total_counts_removed(staff_client, conn):
    client_mod, mod_id = await staff_client("mod_user_t5_1", "moderator")
    client_author, author_id = await staff_client("author_t5_1", None)
    client_other, _ = await staff_client("other_t5_1", None)

    topic_slug = await _get_topic_slug(client_author)

    p1 = (await client_author.post(
        f"/api/v1/community/topics/{topic_slug}/posts",
        json={"title": "Post Active 1", "body": "Body 1"},
    )).json()
    p2 = (await client_author.post(
        f"/api/v1/community/topics/{topic_slug}/posts",
        json={"title": "Post Removed 2", "body": "Body 2"},
    )).json()

    res_rm = await client_mod.post(
        f"/api/v1/admins/moderation/posts/{p2['id']}/remove",
        json={"reason": "spam", "note": "Spam quảng cáo"},
    )
    assert res_rm.status_code == 204

    res_author = await client_author.get("/api/v1/community/users/author_t5_1/posts")
    assert res_author.status_code == 200
    data_author = res_author.json()
    assert data_author["total"] == 2
    items_author = data_author["items"]
    assert len(items_author) == 2
    post_ids_author = [item["id"] for item in items_author]
    assert p1["id"] in post_ids_author
    assert p2["id"] in post_ids_author

    res_other = await client_other.get("/api/v1/community/users/author_t5_1/posts")
    assert res_other.status_code == 200
    data_other = res_other.json()
    assert data_other["total"] == 1
    items_other = data_other["items"]
    assert len(items_other) == 1
    assert items_other[0]["id"] == p1["id"]


@pytest.mark.asyncio
async def test_author_sees_removed_post_with_reason(staff_client, conn):
    client_mod, _ = await staff_client("mod_user_t5_2", "moderator")
    client_author, author_id = await staff_client("author_t5_2", None)

    topic_slug = await _get_topic_slug(client_author)
    p = (await client_author.post(
        f"/api/v1/community/topics/{topic_slug}/posts",
        json={"title": "Post Violation", "body": "Nội dung gốc bí mật"},
    )).json()

    res_rm = await client_mod.post(
        f"/api/v1/admins/moderation/posts/{p['id']}/remove",
        json={"reason": "spam", "note": "Spam bot"},
    )
    assert res_rm.status_code == 204

    post_slug = f"{p['id']}-{p['slug']}"
    res = await client_author.get(f"/api/v1/community/posts/{post_slug}")
    assert res.status_code == 200
    data = res.json()
    assert data["id"] == p["id"]
    assert data["body"] == ""
    assert data["removal"] is not None
    assert data["removal"]["reason"] == "spam"
    assert data["removal"]["label"] == "Spam"
    assert data["removal"]["note"] == "Spam bot"


@pytest.mark.asyncio
async def test_other_user_gets_404_for_removed_post(staff_client, conn):
    client_mod, _ = await staff_client("mod_user_t5_3", "moderator")
    client_author, author_id = await staff_client("author_t5_3", None)
    client_other, _ = await staff_client("other_t5_3", None)

    topic_slug = await _get_topic_slug(client_author)
    p = (await client_author.post(
        f"/api/v1/community/topics/{topic_slug}/posts",
        json={"title": "Post To Remove", "body": "Body"},
    )).json()

    res_rm = await client_mod.post(
        f"/api/v1/admins/moderation/posts/{p['id']}/remove",
        json={"reason": "harassment", "note": "Tấn công cá nhân"},
    )
    assert res_rm.status_code == 204

    post_slug = f"{p['id']}-{p['slug']}"
    res = await client_other.get(f"/api/v1/community/posts/{post_slug}")
    assert res.status_code == 404


@pytest.mark.asyncio
async def test_self_deleted_post_is_404_even_for_author(staff_client, conn):
    client_author, author_id = await staff_client("author_t5_4", None)

    topic_slug = await _get_topic_slug(client_author)
    p = (await client_author.post(
        f"/api/v1/community/topics/{topic_slug}/posts",
        json={"title": "Self Delete Post", "body": "Body to delete"},
    )).json()

    post_slug = f"{p['id']}-{p['slug']}"
    del_res = await client_author.delete(f"/api/v1/community/posts/{post_slug}")
    assert del_res.status_code == 204

    get_res = await client_author.get(f"/api/v1/community/posts/{post_slug}")
    assert get_res.status_code == 404


@pytest.mark.asyncio
async def test_author_cannot_mutate_removed_post(staff_client, conn):
    client_mod, _ = await staff_client("mod_user_t5_5", "moderator")
    client_author, author_id = await staff_client("author_t5_5", None)

    topic_slug = await _get_topic_slug(client_author)
    p = (await client_author.post(
        f"/api/v1/community/topics/{topic_slug}/posts",
        json={"title": "Post To Lock", "body": "Original"},
    )).json()

    res_rm = await client_mod.post(
        f"/api/v1/admins/moderation/posts/{p['id']}/remove",
        json={"reason": "inappropriate"},
    )
    assert res_rm.status_code == 204

    post_slug = f"{p['id']}-{p['slug']}"

    patch_res = await client_author.patch(
        f"/api/v1/community/posts/{post_slug}",
        json={"body": "Try to edit"},
    )
    assert patch_res.status_code == 404

    vote_res = await client_author.post(f"/api/v1/community/posts/{post_slug}/vote")
    assert vote_res.status_code == 404

    unvote_res = await client_author.delete(f"/api/v1/community/posts/{post_slug}/vote")
    assert unvote_res.status_code == 404

    cmt_res = await client_author.post(
        f"/api/v1/community/posts/{post_slug}/comments",
        json={"body": "Try to comment"},
    )
    assert cmt_res.status_code == 404

    del_res = await client_author.delete(f"/api/v1/community/posts/{post_slug}")
    assert del_res.status_code == 404


@pytest.mark.asyncio
async def test_author_sees_own_removed_comment_others_do_not(staff_client, conn):
    client_mod, _ = await staff_client("mod_user_t5_6", "moderator")
    client_post_author, _ = await staff_client("p_author_t5_6", None)
    client_c_author, _ = await staff_client("c_author_t5_6", None)
    client_other, _ = await staff_client("other_t5_6", None)

    topic_slug = await _get_topic_slug(client_post_author)
    p = (await client_post_author.post(
        f"/api/v1/community/topics/{topic_slug}/posts",
        json={"title": "Post With Comments", "body": "Post body"},
    )).json()
    post_slug = f"{p['id']}-{p['slug']}"

    c1 = (await client_c_author.post(
        f"/api/v1/community/posts/{post_slug}/comments",
        json={"body": "Comment 1 will be removed"},
    )).json()
    c2 = (await client_c_author.post(
        f"/api/v1/community/posts/{post_slug}/comments",
        json={"body": "Comment 2 active"},
    )).json()

    res_rm = await client_mod.post(
        f"/api/v1/admins/moderation/comments/{c1['id']}/remove",
        json={"reason": "off_topic", "note": "Lạc đề hoàn toàn"},
    )
    assert res_rm.status_code == 204

    res_c_author = await client_c_author.get(f"/api/v1/community/posts/{post_slug}/comments")
    assert res_c_author.status_code == 200
    items_c = res_c_author.json()["items"]
    c_ids_author = [item["id"] for item in items_c]
    assert c1["id"] in c_ids_author
    assert c2["id"] in c_ids_author
    c1_item = next(item for item in items_c if item["id"] == c1["id"])
    assert c1_item["body"] == ""
    assert c1_item["removal"] is not None
    assert c1_item["removal"]["reason"] == "off_topic"
    assert c1_item["removal"]["label"] == "Off-topic or duplicate"
    assert c1_item["removal"]["note"] == "Lạc đề hoàn toàn"

    res_other = await client_other.get(f"/api/v1/community/posts/{post_slug}/comments")
    assert res_other.status_code == 200
    items_other = res_other.json()["items"]
    c_ids_other = [item["id"] for item in items_other]
    assert c1["id"] not in c_ids_other
    assert c2["id"] in c_ids_other


@pytest.mark.asyncio
async def test_author_post_list_includes_removed_only_for_self(staff_client, conn):
    client_mod, _ = await staff_client("mod_user_t5_7", "moderator")
    client_author, author_id = await staff_client("author_t5_7", None)
    client_other, _ = await staff_client("other_t5_7", None)

    topic_slug = await _get_topic_slug(client_author)
    p = (await client_author.post(
        f"/api/v1/community/topics/{topic_slug}/posts",
        json={"title": "Post Secret Violated", "body": "Sensitive content"},
    )).json()

    res_rm = await client_mod.post(
        f"/api/v1/admins/moderation/posts/{p['id']}/remove",
        json={"reason": "private_info", "note": "Shares alpha secret"},
    )
    assert res_rm.status_code == 204

    res_author = await client_author.get("/api/v1/community/users/author_t5_7/posts")
    assert res_author.status_code == 200
    items_author = res_author.json()["items"]
    p_found = next((item for item in items_author if item["id"] == p["id"]), None)
    assert p_found is not None
    assert p_found["body"] == ""
    assert p_found["removal"] is not None
    assert p_found["removal"]["reason"] == "private_info"
    assert p_found["removal"]["label"] == "Shares someone else's private information or alpha"
    assert p_found["removal"]["note"] == "Shares alpha secret"

    res_other = await client_other.get("/api/v1/community/users/author_t5_7/posts")
    assert res_other.status_code == 200
    items_other = res_other.json()["items"]
    assert all(item["id"] != p["id"] for item in items_other)


@pytest.mark.asyncio
async def test_author_comment_list_includes_removed_only_for_self(staff_client, conn):
    client_mod, _ = await staff_client("mod_user_t5_8", "moderator")
    client_p_author, _ = await staff_client("p_author_t5_8", None)
    client_c_author, c_author_id = await staff_client("c_author_t5_8", None)
    client_other, _ = await staff_client("other_t5_8", None)

    topic_slug = await _get_topic_slug(client_p_author)
    p = (await client_p_author.post(
        f"/api/v1/community/topics/{topic_slug}/posts",
        json={"title": "Post for user comments test", "body": "Post body"},
    )).json()
    post_slug = f"{p['id']}-{p['slug']}"

    c1 = (await client_c_author.post(
        f"/api/v1/community/posts/{post_slug}/comments",
        json={"body": "My comment 1 to remove"},
    )).json()
    c2 = (await client_c_author.post(
        f"/api/v1/community/posts/{post_slug}/comments",
        json={"body": "My comment 2 active"},
    )).json()

    res_rm = await client_mod.post(
        f"/api/v1/admins/moderation/comments/{c1['id']}/remove",
        json={"reason": "spam", "note": "Spam comment"},
    )
    assert res_rm.status_code == 204

    res_author = await client_c_author.get("/api/v1/community/users/c_author_t5_8/comments")
    assert res_author.status_code == 200
    data_author = res_author.json()
    assert data_author["total"] == 2
    items_author = data_author["items"]
    c1_found = next((item for item in items_author if item["id"] == c1["id"]), None)
    assert c1_found is not None
    assert c1_found["body"] == ""
    assert c1_found["removal"] is not None
    assert c1_found["removal"]["reason"] == "spam"
    assert c1_found["removal"]["label"] == "Spam"

    res_other = await client_other.get("/api/v1/community/users/c_author_t5_8/comments")
    assert res_other.status_code == 200
    data_other = res_other.json()
    assert data_other["total"] == 1
    items_other = data_other["items"]
    assert all(item["id"] != c1["id"] for item in items_other)
