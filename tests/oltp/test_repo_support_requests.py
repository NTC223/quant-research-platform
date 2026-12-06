import datetime
import pytest

from app.db import support_requests as repo
from app.db import users as users_repo


async def _user(conn, name, *, staff=False, superuser=False):
    u = await users_repo.create_user(conn, email=f"{name}@example.com", username=name)
    await conn.execute(
        "insert into auth.user_profiles (user_id, first_name, show_name) values ($1, $2, true)",
        u.id, name.title(),
    )
    if staff or superuser:
        await conn.execute(
            "insert into auth.web_staff (user_id, role, granted_at) values ($1, 'moderator', now())",
            u.id,
        )
    return u


async def _new(conn, requester, subject="Loi A", **kw):
    return await repo.create_request(
        conn, requester_id=requester.id, help_type=kw.get("help_type", "bug"),
        category=kw.get("category", "IQC"), subject=subject, description=kw.get("description", "mo ta"),
    )


async def _set_status(conn, rid, status):
    await conn.execute("update support_requests set status = $2 where id = $1", rid, status)


@pytest.mark.asyncio
async def test_create_request_defaults_and_requester_info(conn):
    u = await _user(conn, "reqowner")
    r = await _new(conn, u)
    assert r.status == "open" and r.priority is None
    assert r.assignee_id is None and r.assignee_username is None
    assert r.requester_username == "reqowner" and r.requester_email == "reqowner@example.com"
    assert r.requester_name == "Reqowner"
    assert r.subject == "Loi A" and r.description == "mo ta"
    assert (await repo.get_request(conn, r.id)).id == r.id


@pytest.mark.asyncio
async def test_get_request_unknown_returns_none(conn):
    assert await repo.get_request(conn, 99999999) is None


@pytest.mark.asyncio
async def test_requester_reply_reopens_awaiting_and_solved(conn):
    u = await _user(conn, "reopener")
    for start in ("awaiting_reply", "solved", "open"):
        r = await _new(conn, u, subject=f"from {start}")
        await _set_status(conn, r.id, start)
        c = await repo.add_comment(conn, request_id=r.id, author_id=u.id, body="toi tra loi")
        assert c.author_is_staff is False and c.body == "toi tra loi"
        assert (await repo.get_request(conn, r.id)).status == "open", start


@pytest.mark.asyncio
async def test_requester_cannot_set_status_through_add_comment(conn):
    u = await _user(conn, "nosetstatus")
    r = await _new(conn, u)
    await repo.add_comment(conn, request_id=r.id, author_id=u.id,
                           body="x", status="solved")
    assert (await repo.get_request(conn, r.id)).status == "open"


@pytest.mark.asyncio
async def test_staff_reply_defaults_to_awaiting_reply_and_takes_assignment(conn):
    u = await _user(conn, "reqstaff1")
    staff = await _user(conn, "agent1", superuser=True)
    r = await _new(conn, u)
    c = await repo.add_comment(conn, request_id=r.id, author_id=staff.id, body="da xem")
    assert c.author_is_staff is True
    after = await repo.get_request(conn, r.id)
    assert after.status == "awaiting_reply"
    assert after.assignee_id == staff.id and after.assignee_username == "agent1"


@pytest.mark.asyncio
async def test_staff_can_choose_status_and_does_not_steal_assignment(conn):
    u = await _user(conn, "reqstaff2")
    first = await _user(conn, "agent2a", superuser=True)
    second = await _user(conn, "agent2b", superuser=True)
    r = await _new(conn, u)
    await repo.add_comment(conn, request_id=r.id, author_id=first.id, body="1")
    await repo.add_comment(conn, request_id=r.id, author_id=second.id,
                           body="2", status="solved")
    after = await repo.get_request(conn, r.id)
    assert after.status == "solved"
    assert after.assignee_id == first.id


@pytest.mark.asyncio
async def test_superuser_replying_on_own_request_is_treated_as_requester(conn):
    boss = await _user(conn, "bossreq", superuser=True)
    r = await _new(conn, boss)
    await _set_status(conn, r.id, "solved")
    c = await repo.add_comment(conn, request_id=r.id, author_id=boss.id,
                               body="mo lai", status="solved")
    assert c.author_is_staff is False
    after = await repo.get_request(conn, r.id)
    assert after.status == "open" and after.assignee_id is None


@pytest.mark.asyncio
async def test_add_comment_bumps_last_activity(conn):
    u = await _user(conn, "bumper")
    r = await _new(conn, u)
    await conn.execute("update support_requests set created_at = now() - interval '1 hour' where id = $1", r.id)
    old = (await repo.get_request(conn, r.id)).last_activity_at
    await repo.add_comment(conn, request_id=r.id, author_id=u.id, body="x")
    assert (await repo.get_request(conn, r.id)).last_activity_at > old


@pytest.mark.asyncio
async def test_list_comments_oldest_first_with_staff_flag(conn):
    u = await _user(conn, "ordreq")
    staff = await _user(conn, "ordstaff", superuser=True)
    r = await _new(conn, u)
    a = await repo.add_comment(conn, request_id=r.id, author_id=u.id, body="mot")
    await conn.execute("update support_request_comments set created_at = now() - interval '2 hours' where id = $1", a.id)
    b = await repo.add_comment(conn, request_id=r.id, author_id=staff.id, body="hai")
    items = await repo.list_comments(conn, r.id)
    assert [c.id for c in items] == [a.id, b.id]
    assert [c.author_is_staff for c in items] == [False, True]
    assert items[1].author_username == "ordstaff"


@pytest.mark.asyncio
async def test_attachments_on_request_and_on_comment(conn):
    u = await _user(conn, "attuser")
    r = await _new(conn, u)
    c = await repo.add_comment(conn, request_id=r.id, author_id=u.id, body="x")
    a1 = await repo.add_attachment(conn, request_id=r.id, comment_id=None, uploader_id=u.id,
                                   object_key="k1.png", filename="a.png", content_type="image/png", size_bytes=10)
    a2 = await repo.add_attachment(conn, request_id=r.id, comment_id=c.id, uploader_id=u.id,
                                   object_key="k2.pdf", filename="b.pdf", content_type="application/pdf", size_bytes=20)
    items = await repo.list_attachments(conn, r.id)
    assert [(i.id, i.comment_id) for i in items] == [(a1.id, None), (a2.id, c.id)]
    got = await repo.get_attachment(conn, a2.id)
    assert got.filename == "b.pdf" and got.size_bytes == 20 and got.request_id == r.id
    assert await repo.get_attachment(conn, 99999999) is None


@pytest.mark.asyncio
async def test_list_only_own_requests_newest_activity_first_and_count(conn):
    a = await _user(conn, "lister_a")
    b = await _user(conn, "lister_b")
    r1 = await _new(conn, a, subject="cu")
    r2 = await _new(conn, a, subject="moi")
    await _new(conn, b, subject="cua nguoi khac")
    await conn.execute("update support_requests set created_at = now() - interval '3 hours' where id = $1", r1.id)
    items = await repo.list_requests_by_requester(conn, requester_id=a.id)
    assert [i.id for i in items] == [r2.id, r1.id]
    assert await repo.count_requests_by_requester(conn, requester_id=a.id) == 2


@pytest.mark.asyncio
async def test_list_filters_by_status_and_paginates(conn):
    u = await _user(conn, "filterer")
    ids = []
    for i, st in enumerate(["open", "solved", "awaiting_reply", "solved"]):
        r = await _new(conn, u, subject=f"r{i}")
        await _set_status(conn, r.id, st)
        await conn.execute(
            "update support_requests set created_at = now() - ($2 || ' minutes')::interval where id = $1",
            r.id, str(i),
        )
        ids.append(r.id)
    solved = await repo.list_requests_by_requester(conn, requester_id=u.id, status="solved")
    assert [i.id for i in solved] == [ids[1], ids[3]]
    assert await repo.count_requests_by_requester(conn, requester_id=u.id, status="solved") == 2
    page2 = await repo.list_requests_by_requester(conn, requester_id=u.id, skip=2, limit=2)
    assert [i.id for i in page2] == [ids[2], ids[3]]


@pytest.mark.asyncio
async def test_search_matches_subject_case_insensitively_and_escapes_wildcards(conn):
    u = await _user(conn, "searcher")
    await _new(conn, u, subject="OS Testing Status stuck")
    await _new(conn, u, subject="100% done")
    await _new(conn, u, subject="under_score")
    await _new(conn, u, subject="xx")
    assert len(await repo.list_requests_by_requester(conn, requester_id=u.id, q="testing status")) == 1
    pct = await repo.list_requests_by_requester(conn, requester_id=u.id, q="%")
    assert [i.subject for i in pct] == ["100% done"]
    under = await repo.list_requests_by_requester(conn, requester_id=u.id, q="_")
    assert [i.subject for i in under] == ["under_score"]
    assert await repo.count_requests_by_requester(conn, requester_id=u.id, q="%") == 1


@pytest.mark.asyncio
async def test_staff_flag_from_web_staff(conn):
    u = await _user(conn, "staff_flag_req")
    staff = await _user(conn, "staff_flag_agent")
    regular = await _user(conn, "staff_flag_reg")
    await conn.execute(
        "insert into web_staff (user_id, role, granted_at) values ($1, 'moderator', now())",
        staff.id,
    )
    r = await _new(conn, u)
    c_staff = await repo.add_comment(conn, request_id=r.id, author_id=staff.id, body="staff reply")
    assert c_staff.author_is_staff is True
    c_reg = await repo.add_comment(conn, request_id=r.id, author_id=regular.id, body="regular reply")
    assert c_reg.author_is_staff is False


@pytest.mark.asyncio
async def test_last_activity_from_comments(conn):
    u = await _user(conn, "act_req_user")
    r = await _new(conn, u, subject="Test activity")
    r0 = await repo.get_request(conn, r.id)
    assert r0.last_activity_at == r0.created_at

    c1 = await repo.add_comment(conn, request_id=r.id, author_id=u.id, body="first comment")
    await conn.execute(
        "update support_request_comments set created_at = $2 where id = $1",
        c1.id,
        r0.created_at + datetime.timedelta(hours=2),
    )
    r1 = await repo.get_request(conn, r.id)
    comments = await repo.list_comments(conn, r.id)
    assert r1.last_activity_at == comments[0].created_at


