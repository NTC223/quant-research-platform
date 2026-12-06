import sys
from pathlib import Path

if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))

import pytest
from conftest import make_test_token

from app.db.users import upsert_user_from_claims
from app.main import app
from app.services import request_attachments as ra
from app.services import support_mail as sm

BASE = "/api/v1/requests"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


class MemoryStore:
    def __init__(self, fail_on_put: int | None = None):
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.fail_on_put = fail_on_put
        self.puts = 0

    def put(self, name, data, content_type):
        self.puts += 1
        if self.fail_on_put == self.puts:
            raise RuntimeError("minio down")
        self.objects[name] = (data, content_type)

    def get(self, name):
        item = self.objects.get(name)
        return item[0] if item else None

    def delete(self, name):
        self.objects.pop(name, None)


class FakeMailer:
    def __init__(self, raise_on_send=False):
        self.sent = []
        self.raise_on_send = raise_on_send

    def send(self, message):
        if self.raise_on_send:
            raise RuntimeError("smtp down")
        self.sent.append(message)


@pytest.fixture
def store():
    s = MemoryStore()
    app.dependency_overrides[ra.get_attachment_store] = lambda: s
    yield s
    app.dependency_overrides.pop(ra.get_attachment_store, None)


@pytest.fixture
def mailer():
    m = FakeMailer()
    app.dependency_overrides[sm.get_mailer] = lambda: m
    yield m
    app.dependency_overrides.pop(sm.get_mailer, None)


async def _who(conn, name, *, superuser=False):
    claims = {"sub": f"sub-{name}", "email": f"{name}@example.com", "preferred_username": name,
              "email_verified": True}
    user = await upsert_user_from_claims(conn, claims)
    if superuser:
        await conn.execute(
            "insert into auth.web_staff (user_id, role, granted_at) "
            "select $1, 'moderator', now() "
            "where not exists (select 1 from auth.web_staff where user_id = $1 and revoked_at is null)",
            user.id,
        )
    token = make_test_token(sub=claims["sub"], email=claims["email"], username=name)
    return user, {"Authorization": f"Bearer {token}"}


FORM = {"help_type": "bug", "category": "IQC", "subject": "Loi A", "description": "mo ta loi"}


async def _create(client, headers, *, files=None, **over):
    data = {**FORM, **over}
    return await client.post(BASE, data=data, headers=headers,
                             files=[("files", f) for f in (files or [])] or None)


def _png(name="a.png", data=PNG):
    return (name, data, "image/png")


@pytest.mark.asyncio
async def test_create_returns_detail_open_without_comments_and_stores_files(client, conn, store, mailer):
    user, h = await _who(conn, "creator1")
    r = await _create(client, h, files=[_png("a.png"), ("b.pdf", b"%PDF-1.4 x", "application/pdf")])
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["status"] == "open" and d["priority"] is None and d["assignee_username"] is None
    assert d["subject"] == "Loi A" and d["description"] == "mo ta loi" and d["help_type"] == "bug"
    assert d["requester_username"] == "creator1" and d["comments"] == []
    assert [a["filename"] for a in d["attachments"]] == ["a.png", "b.pdf"]
    assert d["attachments"][0]["size_bytes"] == len(PNG)
    assert d["attachments"][0]["url"] == f"{BASE}/{d['id']}/attachments/{d['attachments'][0]['id']}"
    assert len(store.objects) == 2
    assert await conn.fetchval("select count(*) from support_request_comments") == 0


@pytest.mark.asyncio
async def test_create_sanitises_filename(client, conn, store, mailer):
    _, h = await _who(conn, "creator2")
    r = await _create(client, h, files=[_png("../../evil.png")])
    assert r.json()["attachments"][0]["filename"] == "evil.png"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "over",
    [{"description": ""}, {"subject": "   "}, {"help_type": "other"}, {"category": "Nope"}],
)
async def test_create_rejects_invalid_fields(client, conn, store, mailer, over):
    _, h = await _who(conn, "creator3")
    r = await _create(client, h, **over)
    assert r.status_code == 422
    assert (await client.get(BASE, headers=h)).json()["total"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["a.html", "a.svg", "a.exe", "evil.png.exe"])
async def test_create_rejects_disallowed_extensions_and_leaves_nothing(client, conn, store, mailer, bad):
    _, h = await _who(conn, "creator4")
    r = await _create(client, h, files=[_png("ok.png"), _png("ok2.png"), (bad, b"x", "image/png")])
    assert r.status_code == 415
    assert (await client.get(BASE, headers=h)).json()["total"] == 0
    assert store.objects == {} and mailer.sent == []


@pytest.mark.asyncio
async def test_create_rejects_too_many_empty_and_oversized_files(client, conn, store, mailer):
    _, h = await _who(conn, "creator5")
    assert (await _create(client, h, files=[_png(f"{i}.png") for i in range(6)])).status_code == 422
    assert (await _create(client, h, files=[("e.png", b"", "image/png")])).status_code == 422
    big = b"\x00" * (ra.MAX_FILE_BYTES + 1)
    assert (await _create(client, h, files=[("big.png", big, "image/png")])).status_code == 413
    ok = b"\x00" * ra.MAX_FILE_BYTES
    assert (await _create(client, h, files=[("ok.png", ok, "image/png")])).status_code == 201
    assert (await client.get(BASE, headers=h)).json()["total"] == 1


@pytest.mark.asyncio
async def test_create_rolls_back_when_storage_fails_midway(client, conn, mailer):
    s = MemoryStore(fail_on_put=2)
    app.dependency_overrides[ra.get_attachment_store] = lambda: s
    try:
        _, h = await _who(conn, "creator6")
        r = await _create(client, h, files=[_png("1.png"), _png("2.png"), _png("3.png")])
        assert r.status_code == 502
        assert (await client.get(BASE, headers=h)).json()["total"] == 0
        assert s.objects == {}
        assert mailer.sent == []
    finally:
        app.dependency_overrides.pop(ra.get_attachment_store, None)


@pytest.mark.asyncio
async def test_create_sends_one_email_to_support_and_survives_smtp_failure(client, conn, store, mailer):
    _, h = await _who(conn, "creator7")
    r = await _create(client, h, subject="Gui support")
    rid = r.json()["id"]
    assert len(mailer.sent) == 1
    m = mailer.sent[0]
    assert m["To"].addresses[0].addr_spec == "nth.cong.2004@gmail.com"
    assert m["Subject"] == f"[Request #{rid}] Gui support"

    broken = FakeMailer(raise_on_send=True)
    app.dependency_overrides[sm.get_mailer] = lambda: broken
    r2 = await _create(client, h, subject="Van tao duoc")
    assert r2.status_code == 201


@pytest.mark.asyncio
async def test_endpoints_require_login(client, store, mailer):
    assert (await client.get(BASE)).status_code in (401, 403)
    assert (await client.post(BASE, data=FORM)).status_code in (401, 403)


@pytest.mark.asyncio
async def test_list_returns_only_my_requests_with_filters_and_paging(client, conn, store, mailer):
    me, h = await _who(conn, "lister1")
    other, h2 = await _who(conn, "lister2")
    a = (await _create(client, h, subject="OS Testing stuck")).json()["id"]
    b = (await _create(client, h, subject="Other thing")).json()["id"]
    await _create(client, h2, subject="Cua nguoi khac")
    await conn.execute("update support_requests set status='solved', created_at = now() - interval '1 hour' where id=$1", a)

    d = (await client.get(BASE, headers=h)).json()
    assert [i["id"] for i in d["items"]] == [b, a]
    assert set(d["items"][0]) == {"id", "subject", "status", "created_at", "last_activity_at"}
    assert d["total"] == 2 and d["page"] == 1 and d["pages"] == 1
    assert [i["id"] for i in (await client.get(f"{BASE}?status=solved", headers=h)).json()["items"]] == [a]
    assert [i["id"] for i in (await client.get(f"{BASE}?q=testing", headers=h)).json()["items"]] == [a]
    assert (await client.get(f"{BASE}?size=1&page=2", headers=h)).json()["items"][0]["id"] == a
    assert (await client.get(f"{BASE}?status=closed", headers=h)).status_code == 422


@pytest.mark.asyncio
async def test_superuser_list_still_shows_only_own(client, conn, store, mailer):
    _, h = await _who(conn, "owner8")
    _, adm = await _who(conn, "agent8", superuser=True)
    await _create(client, h)
    assert (await client.get(BASE, headers=adm)).json()["total"] == 0


@pytest.mark.asyncio
async def test_detail_visible_to_owner_and_superuser_only(client, conn, store, mailer):
    _, h = await _who(conn, "owner9")
    _, other = await _who(conn, "other9")
    _, adm = await _who(conn, "agent9", superuser=True)
    rid = (await _create(client, h)).json()["id"]
    assert (await client.get(f"{BASE}/{rid}", headers=h)).status_code == 200
    assert (await client.get(f"{BASE}/{rid}", headers=adm)).status_code == 200
    assert (await client.get(f"{BASE}/{rid}", headers=other)).status_code == 404
    assert (await client.get(f"{BASE}/99999999", headers=h)).status_code == 404


@pytest.mark.asyncio
async def test_requester_comment_reopens_and_sends_no_email(client, conn, store, mailer):
    _, h = await _who(conn, "owner10")
    rid = (await _create(client, h)).json()["id"]
    mailer.sent.clear()
    await conn.execute("update support_requests set status='solved' where id=$1", rid)
    r = await client.post(f"{BASE}/{rid}/comments", data={"body": "van loi", "status": "solved"},
                          headers=h, files=[("files", _png("c.png"))])
    assert r.status_code == 201
    c = r.json()
    assert c["body"] == "van loi" and c["is_staff"] is False
    assert [a["filename"] for a in c["attachments"]] == ["c.png"]
    d = (await client.get(f"{BASE}/{rid}", headers=h)).json()
    assert d["status"] == "open"
    assert len(d["comments"]) == 1 and d["attachments"] == []
    assert mailer.sent == []


@pytest.mark.asyncio
async def test_comment_validation_and_permissions(client, conn, store, mailer):
    _, h = await _who(conn, "owner11")
    _, other = await _who(conn, "other11")
    rid = (await _create(client, h)).json()["id"]
    assert (await client.post(f"{BASE}/{rid}/comments", data={"body": "   "}, headers=h)).status_code == 422
    assert (await client.post(f"{BASE}/{rid}/comments", data={"body": "x"}, headers=other)).status_code == 404
    assert (await client.post(f"{BASE}/99999999/comments", data={"body": "x"}, headers=h)).status_code == 404
    bad = await client.post(f"{BASE}/{rid}/comments", data={"body": "x"}, headers=h,
                            files=[("files", ("a.exe", b"x", "application/octet-stream"))])
    assert bad.status_code == 415
    assert (await client.get(f"{BASE}/{rid}", headers=h)).json()["comments"] == []


@pytest.mark.asyncio
async def test_staff_reply_sets_status_assignee_and_emails_requester(client, conn, store, mailer):
    owner, h = await _who(conn, "owner12")
    _, adm = await _who(conn, "agent12", superuser=True)
    rid = (await _create(client, h, files=[_png("orig.png")])).json()["id"]
    mailer.sent.clear()

    r = await client.post(f"{BASE}/{rid}/comments", data={"body": "Da xem, cam on."},
                          headers=adm, files=[("files", _png("fix.png"))])
    assert r.status_code == 201 and r.json()["is_staff"] is True
    d = (await client.get(f"{BASE}/{rid}", headers=h)).json()
    assert d["status"] == "awaiting_reply" and d["assignee_username"] == "agent12"

    assert len(mailer.sent) == 1
    m = mailer.sent[0]
    assert m["To"].addresses[0].addr_spec == "owner12@example.com"
    assert m["Subject"] == f"[Request #{rid}] Loi A"
    body = m.get_content()
    assert body.splitlines()[0].startswith(f"Your request ({rid}) has been updated.")
    assert "Da xem, cam on." in body and "mo ta loi" in body
    assert "fix.png" in body and "orig.png" in body

    await client.post(f"{BASE}/{rid}/comments", data={"body": "xong", "status": "solved"}, headers=adm)
    assert (await client.get(f"{BASE}/{rid}", headers=h)).json()["status"] == "solved"
    assert len(mailer.sent) == 2


@pytest.mark.asyncio
async def test_superuser_replying_on_own_request_gets_requester_treatment_and_no_email(client, conn, store, mailer):
    _, adm = await _who(conn, "boss13", superuser=True)
    rid = (await _create(client, adm)).json()["id"]
    mailer.sent.clear()
    await conn.execute("update support_requests set status='solved' where id=$1", rid)
    r = await client.post(f"{BASE}/{rid}/comments", data={"body": "mo lai"}, headers=adm)
    assert r.json()["is_staff"] is False
    assert (await client.get(f"{BASE}/{rid}", headers=adm)).json()["status"] == "open"
    assert mailer.sent == []


@pytest.mark.asyncio
async def test_download_headers_and_permissions(client, conn, store, mailer):
    _, h = await _who(conn, "owner14")
    _, other = await _who(conn, "other14")
    _, adm = await _who(conn, "agent14", superuser=True)
    d = (await _create(client, h, files=[_png("báo cáo.png")])).json()
    url = d["attachments"][0]["url"]

    r = await client.get(url, headers=h)
    assert r.status_code == 200 and r.content == PNG
    assert r.headers["content-type"] == "image/png"
    cd = r.headers["content-disposition"]
    assert cd.startswith("attachment;") and "filename*=UTF-8''b%C3%A1o%20c%C3%A1o.png" in cd
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["content-security-policy"] == "default-src 'none'; sandbox"

    assert (await client.get(url, headers=adm)).status_code == 200
    assert (await client.get(url, headers=other)).status_code == 404

    rid2 = (await _create(client, h)).json()["id"]
    aid = d["attachments"][0]["id"]
    assert (await client.get(f"{BASE}/{rid2}/attachments/{aid}", headers=h)).status_code == 404
    assert (await client.get(f"{BASE}/{d['id']}/attachments/99999999", headers=h)).status_code == 404
    store.objects.clear()
    assert (await client.get(url, headers=h)).status_code == 404


class _Abort(BaseException):
    pass


class _AbortingStore(MemoryStore):
    def put(self, name, data, content_type):
        if self.puts == 1:
            self.puts += 1
            raise _Abort()
        super().put(name, data, content_type)


@pytest.mark.asyncio
async def test_create_cleans_up_uploaded_objects_when_cancelled_midway(client, conn, mailer):
    s = _AbortingStore()
    app.dependency_overrides[ra.get_attachment_store] = lambda: s
    try:
        _, h = await _who(conn, "creator_cancel")
        with pytest.raises(_Abort):
            await _create(client, h, files=[_png("1.png"), _png("2.png")])
        assert s.objects == {}
        assert mailer.sent == []
    finally:
        app.dependency_overrides.pop(ra.get_attachment_store, None)


@pytest.mark.asyncio
async def test_admin_list_status_change_reopen_and_audit(client, conn, store, mailer):
    _, h = await _who(conn, "owner20")
    _, plain = await _who(conn, "plain20")
    _, adm = await _who(conn, "agent20", superuser=True)
    rid = (await _create(client, h)).json()["id"]
    adm_url = "/api/v1/admins/requests"

    assert (await client.get(adm_url, headers=plain)).status_code == 403
    r = await client.get(adm_url, headers=adm)
    assert r.status_code == 200
    assert rid in [i["id"] for i in r.json()["items"]]
    assert r.json()["counts"]["open"] >= 1
    assert (await client.get(adm_url, params={"status": "solved"}, headers=adm)).json()["total"] == 0

    await client.post(f"{BASE}/{rid}/comments", data={"body": "da xem"}, headers=adm)
    r = await client.post(f"{adm_url}/{rid}/status", json={"status": "solved"}, headers=adm)
    assert r.status_code == 200
    assert (await client.get(f"{BASE}/{rid}", headers=h)).json()["status"] == "solved"
    assert (await client.post(f"{adm_url}/999999/status", json={"status": "solved"}, headers=adm)).status_code == 404

    await client.post(f"{BASE}/{rid}/comments", data={"body": "van loi"}, headers=h)
    assert (await client.get(f"{BASE}/{rid}", headers=h)).json()["status"] == "open"

    actions = [x["action"] for x in await conn.fetch(
        "select action from auth.web_staff_audit where target_type='support_request' and target_id=$1 order by id", rid)]
    assert actions == ["request.reply", "request.solve"]
