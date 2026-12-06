import httpx
import pytest

from iam import authz
from iam.config import Settings
from iam.identity import decode_groups, decode_header_value, encode_groups, encode_header_value, parse_groups
from iam.main import create_app

ALLOW_ALL = [("AdministratorAccess", {"Version": "2026-10-09", "Statement": [{"Effect": "Allow", "Action": "*", "Resource": "*"}]})]


class FakePool:
    def acquire(self):
        return self

    async def __aenter__(self):
        return object()

    async def __aexit__(self, *exc):
        return False


def make_client(monkeypatch, handler, policies=ALLOW_ALL):
    calls = []

    async def fake_policies_for(conn, sub, groups):
        calls.append((sub, tuple(groups)))
        return policies

    monkeypatch.setattr(authz, "policies_for", fake_policies_for)
    settings = Settings(
        database_url="postgresql://x",
        keycloak_base_url="http://kc",
        keycloak_client_secret="s",
        oauth2_auth_url="http://oauth2proxy/oauth2/auth",
    )
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app = create_app(settings, kc=object(), pool=FakePool(), http=http)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://iam"), calls


def logged_in(request):
    return httpx.Response(
        202,
        headers={
            "X-Auth-Request-User": "sub-1",
            "X-Auth-Request-Email": "a@b.c",
            "X-Auth-Request-Preferred-Username": "alice",
            "X-Auth-Request-Groups": "de, role:offline_access, admins",
        },
    )


def test_parse_groups():
    assert parse_groups("de, admins,,role:offline_access, de") == ("de", "admins")
    assert parse_groups(None) == ()
    assert parse_groups("") == ()


async def test_healthz(monkeypatch):
    client, _ = make_client(monkeypatch, logged_in)
    assert (await client.get("/healthz")).status_code == 200


async def test_not_logged_in_returns_401(monkeypatch):
    client, calls = make_client(monkeypatch, lambda r: httpx.Response(401))
    assert (await client.get("/authz", params={"action": "portal:Access"})).status_code == 401
    assert calls == []


async def test_oauth2_403_maps_to_401(monkeypatch):
    client, _ = make_client(monkeypatch, lambda r: httpx.Response(403))
    assert (await client.get("/authz", params={"action": "portal:Access"})).status_code == 401


async def test_allowed_returns_202_with_identity_headers(monkeypatch):
    client, calls = make_client(monkeypatch, logged_in)
    r = await client.get("/authz", params={"action": "airflow:Access"})
    assert r.status_code == 202
    assert r.headers["X-Auth-Request-User"] == "sub-1"
    assert r.headers["X-Auth-Request-Email"] == "a@b.c"
    assert r.headers["X-Auth-Request-Preferred-Username"] == "alice"
    assert r.headers["X-Auth-Request-Groups"] == "de,admins"
    assert calls == [("sub-1", ("de", "admins"))]


async def test_denied_returns_401(monkeypatch):
    client, _ = make_client(monkeypatch, logged_in, policies=[])
    r = await client.get("/authz", params={"action": "airflow:Access"})
    assert r.status_code == 401
    assert "X-Auth-Request-User" not in r.headers


async def test_denied_still_copies_set_cookie(monkeypatch):
    def handler(request):
        base = logged_in(request)
        return httpx.Response(202, headers=[*base.headers.raw, (b"Set-Cookie", b"_sunstack_internal=new")])

    client, _ = make_client(monkeypatch, handler, policies=[])
    r = await client.get("/authz", params={"action": "airflow:Access"})
    assert r.status_code == 401
    assert r.headers.get_list("set-cookie") == ["_sunstack_internal=new"]


@pytest.mark.parametrize("status", [401, 403])
async def test_authn_not_logged_in_returns_401(monkeypatch, status):
    client, _ = make_client(monkeypatch, lambda r: httpx.Response(status))
    assert (await client.get("/authn")).status_code == 401


async def test_authn_logged_in_returns_202_with_identity(monkeypatch):
    client, _ = make_client(monkeypatch, logged_in)
    r = await client.get("/authn")
    assert r.status_code == 202
    assert r.headers["X-Auth-Request-User"] == "sub-1"
    assert decode_groups(r.headers["X-Auth-Request-Groups"]) == ("de", "admins")


async def test_authn_non_ascii_identity_encoded(monkeypatch):
    def handler(request):
        return httpx.Response(
            202,
            headers=[
                (b"X-Auth-Request-User", b"sub-1"),
                (b"X-Auth-Request-Email", b"a@b.c"),
                (b"X-Auth-Request-Preferred-Username", "Nguyễn Mạnh".encode()),
                (b"X-Auth-Request-Groups", "Kỹ sư, de".encode()),
            ],
        )

    client, _ = make_client(monkeypatch, handler)
    r = await client.get("/authn")
    assert r.status_code == 202
    assert decode_header_value(r.headers["X-Auth-Request-Preferred-Username"]) == "Nguyễn Mạnh"
    assert decode_groups(r.headers["X-Auth-Request-Groups"]) == ("Kỹ sư", "de")


async def test_authn_missing_sub_returns_500(monkeypatch):
    client, _ = make_client(monkeypatch, lambda r: httpx.Response(202, headers={"X-Auth-Request-Email": "a@b.c"}))
    assert (await client.get("/authn")).status_code == 500


async def test_authn_oauth2_unreachable_returns_500(monkeypatch):
    def boom(request):
        raise httpx.ConnectError("down")

    client, _ = make_client(monkeypatch, boom)
    assert (await client.get("/authn")).status_code == 500


async def test_authn_unexpected_status_returns_500(monkeypatch):
    client, _ = make_client(monkeypatch, lambda r: httpx.Response(502))
    assert (await client.get("/authn")).status_code == 500


async def test_authn_never_touches_db(monkeypatch):
    client, calls = make_client(monkeypatch, logged_in)
    assert (await client.get("/authn")).status_code == 202
    assert calls == []


@pytest.mark.parametrize("params", [{}, {"action": "nope:Access"}, {"action": ""}])
async def test_unknown_action_returns_500(monkeypatch, params):
    client, _ = make_client(monkeypatch, logged_in)
    assert (await client.get("/authz", params=params)).status_code == 500


async def test_oauth2_unreachable_returns_500(monkeypatch):
    def boom(request):
        raise httpx.ConnectError("down")

    client, _ = make_client(monkeypatch, boom)
    assert (await client.get("/authz", params={"action": "portal:Access"})).status_code == 500


async def test_oauth2_5xx_returns_500(monkeypatch):
    client, _ = make_client(monkeypatch, lambda r: httpx.Response(502))
    assert (await client.get("/authz", params={"action": "portal:Access"})).status_code == 500


async def test_oauth2_unexpected_status_returns_500(monkeypatch):
    client, _ = make_client(monkeypatch, lambda r: httpx.Response(200))
    assert (await client.get("/authz", params={"action": "portal:Access"})).status_code == 500


async def test_store_failure_returns_500(monkeypatch):
    client, _ = make_client(monkeypatch, logged_in)

    async def broken(conn, sub, groups):
        raise RuntimeError("db down")

    monkeypatch.setattr(authz, "policies_for", broken)
    assert (await client.get("/authz", params={"action": "portal:Access"})).status_code == 500


async def test_cookie_forwarded_to_oauth2(monkeypatch):
    seen = {}

    def handler(request):
        seen["cookie"] = request.headers.get("cookie")
        seen["url"] = str(request.url)
        return logged_in(request)

    client, _ = make_client(monkeypatch, handler)
    r = await client.get("/authz", params={"action": "portal:Access"}, headers={"Cookie": "_sunstack_internal=abc"})
    assert r.status_code == 202
    assert seen["cookie"] == "_sunstack_internal=abc"
    assert seen["url"] == "http://oauth2proxy/oauth2/auth"


@pytest.mark.parametrize("status,expected", [(202, 202), (401, 401)])
async def test_set_cookie_copied_from_oauth2(monkeypatch, status, expected):
    def handler(request):
        base = logged_in(request) if status == 202 else httpx.Response(401)
        return httpx.Response(
            status,
            headers=[*base.headers.raw, (b"Set-Cookie", b"_sunstack_internal_0=a; Path=/"), (b"Set-Cookie", b"_sunstack_internal_1=b; Path=/")],
        )

    client, _ = make_client(monkeypatch, handler)
    r = await client.get("/authz", params={"action": "portal:Access"})
    assert r.status_code == expected
    assert r.headers.get_list("set-cookie") == ["_sunstack_internal_0=a; Path=/", "_sunstack_internal_1=b; Path=/"]


def test_header_value_round_trip():
    for v in ["plain", "Kỹ sư", "a,b", "50%", "a%2Cb", "", "x y"]:
        assert decode_header_value(encode_header_value(v)) == v
    assert encode_header_value("de") == "de"
    assert "," not in encode_header_value("a,b") and "%" in encode_header_value("a,b")
    groups = ("Kỹ sư", "a,b", "50%", "de")
    assert decode_groups(encode_groups(groups)) == groups
    assert encode_groups(groups).isascii()


async def test_non_ascii_identity_allowed_and_encoded(monkeypatch):
    def handler(request):
        return httpx.Response(
            202,
            headers=[
                (b"X-Auth-Request-User", b"sub-1"),
                (b"X-Auth-Request-Email", b"a@b.c"),
                (b"X-Auth-Request-Preferred-Username", "sỹ".encode()),
                (b"X-Auth-Request-Groups", "Kỹ sư, de".encode()),
            ],
        )

    client, calls = make_client(monkeypatch, handler)
    r = await client.get("/authz", params={"action": "portal:Access"})
    assert r.status_code == 202
    assert calls == [("sub-1", ("Kỹ sư", "de"))]
    assert decode_header_value(r.headers["X-Auth-Request-Preferred-Username"]) == "sỹ"
    assert decode_groups(r.headers["X-Auth-Request-Groups"]) == ("Kỹ sư", "de")
