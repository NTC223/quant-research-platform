import json

import httpx
import pytest

from iam import store
from iam.keycloak import KeycloakAdmin, KeycloakRejected

BASE = "http://kc"


def make(handler):
    calls = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path.endswith("/protocol/openid-connect/token"):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 300})
        return handler(request)

    kc = KeycloakAdmin(BASE, "internal", "iam-admin", "secret", transport=httpx.MockTransport(wrapped))
    return kc, calls


async def test_token_cached_between_calls():
    kc, calls = make(lambda r: httpx.Response(200, json=[]))
    await kc.list_users()
    await kc.list_groups()
    await kc.aclose()
    tokens = [c for c in calls if c.url.path.endswith("/protocol/openid-connect/token")]
    assert len(tokens) == 1
    assert tokens[0].url.path == "/realms/internal/protocol/openid-connect/token"
    assert calls[1].headers["Authorization"] == "Bearer tok"
    assert calls[1].url.path == "/admin/realms/internal/users"


async def test_create_user_sets_temporary_password_and_returns_id():
    def handler(r):
        return httpx.Response(201, headers={"Location": f"{BASE}/admin/realms/internal/users/abc-123"})

    kc, calls = make(handler)
    uid, pw = await kc.create_user("bob", "bob@x.org", "Bob", "Lee")
    await kc.aclose()
    body = json.loads(calls[-1].content)
    assert uid == "abc-123"
    assert len(pw) >= 12
    assert body["credentials"][0]["temporary"] is True
    assert body["credentials"][0]["value"] == pw
    assert body["emailVerified"] is True
    assert body["enabled"] is True


async def test_404_maps_to_notfound():
    kc, _ = make(lambda r: httpx.Response(404))
    with pytest.raises(store.NotFound):
        await kc.get_user("nope")
    await kc.aclose()


async def test_409_maps_to_conflict():
    kc, _ = make(lambda r: httpx.Response(409))
    with pytest.raises(store.Conflict):
        await kc.create_group("g")
    await kc.aclose()


async def test_other_error_raises_http_status_error():
    kc, _ = make(lambda r: httpx.Response(500))
    with pytest.raises(httpx.HTTPStatusError):
        await kc.list_users()
    await kc.aclose()


async def test_user_groups_returns_names():
    kc, _ = make(lambda r: httpx.Response(200, json=[{"id": "1", "name": "a"}, {"id": "2", "name": "b"}]))
    assert await kc.user_groups("u") == ["a", "b"]
    await kc.aclose()


async def test_group_id_by_name_and_missing():
    kc, _ = make(lambda r: httpx.Response(200, json=[{"id": "1", "name": "a"}]))
    assert await kc.group_id("a") == "1"
    with pytest.raises(store.NotFound):
        await kc.group_id("zzz")
    await kc.aclose()


async def test_reset_password_sends_temporary():
    kc, calls = make(lambda r: httpx.Response(204))
    pw = await kc.reset_password("u1")
    await kc.aclose()
    body = json.loads(calls[-1].content)
    assert calls[-1].method == "PUT" and calls[-1].url.path.endswith("/users/u1/reset-password")
    assert body == {"type": "password", "value": pw, "temporary": True}


async def test_set_enabled_puts_full_representation():
    user = {"id": "u1", "username": "bob", "email": "b@x.org", "firstName": "Bob", "lastName": "Lee", "enabled": True}

    def handler(r):
        return httpx.Response(200, json=user) if r.method == "GET" else httpx.Response(204)

    kc, calls = make(handler)
    await kc.set_enabled("u1", False)
    await kc.aclose()
    put = calls[-1]
    assert put.method == "PUT" and put.url.path == "/admin/realms/internal/users/u1"
    body = json.loads(put.content)
    assert body == {**user, "enabled": False}


@pytest.mark.parametrize(
    "call,raw",
    [
        (lambda kc: kc.get_user("u1?x"), b"/admin/realms/internal/users/u1%3Fx"),
        (lambda kc: kc.reset_password("u1/../x"), b"/admin/realms/internal/users/u1%2F..%2Fx/reset-password"),
        (lambda kc: kc.delete_user("a#b"), b"/admin/realms/internal/users/a%23b"),
        (lambda kc: kc.user_groups("a b"), b"/admin/realms/internal/users/a%20b/groups"),
        (lambda kc: kc.add_to_group("u?", "g/1"), b"/admin/realms/internal/users/u%3F/groups/g%2F1"),
        (lambda kc: kc.remove_from_group("u?", "g/1"), b"/admin/realms/internal/users/u%3F/groups/g%2F1"),
        (lambda kc: kc.delete_group("g?"), b"/admin/realms/internal/groups/g%3F"),
        (lambda kc: kc.group_members("g?"), b"/admin/realms/internal/groups/g%3F/members"),
    ],
)
async def test_ids_are_percent_encoded_in_path(call, raw):
    kc, calls = make(lambda r: httpx.Response(200, json=[]) if r.method == "GET" else httpx.Response(204))
    await call(kc)
    await kc.aclose()
    assert calls[-1].url.raw_path.split(b"?")[0] == raw
    assert calls[-1].url.query in (b"", b"max=1000")


@pytest.mark.parametrize("bad", ["", ".", ".."])
async def test_dot_segments_never_reach_keycloak(bad):
    kc, calls = make(lambda r: httpx.Response(200, json={}))
    with pytest.raises(store.NotFound):
        await kc.get_user(bad)
    await kc.aclose()
    assert not [c for c in calls if "/admin/" in c.url.path]


async def test_400_maps_to_rejected_with_error_message():
    kc, _ = make(lambda r: httpx.Response(400, json={"errorMessage": "invalidEmailMessage"}))
    with pytest.raises(KeycloakRejected, match="invalidEmailMessage"):
        await kc.create_user("bob", "not-an-email", "", "")
    await kc.aclose()


async def test_400_without_json_still_rejected():
    kc, _ = make(lambda r: httpx.Response(400, text="bad"))
    with pytest.raises(KeycloakRejected):
        await kc.create_user("bob", "x", "", "")
    await kc.aclose()
