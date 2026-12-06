import logging

import httpx
from fastapi import APIRouter, Depends, Request, Response

from iam.catalog import ACTIONS
from iam.config import Settings
from iam.identity import Principal, encode_groups, encode_header_value, parse_groups
from iam.policy import evaluate
from iam.store import policies_for

log = logging.getLogger("iam.authz")
router = APIRouter()


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_pool(request: Request):
    return request.app.state.pool


def get_kc(request: Request):
    return request.app.state.kc


def get_http(request: Request) -> httpx.AsyncClient:
    return request.app.state.http


def _with_cookies(resp: Response, cookies: list[str]) -> Response:
    for c in cookies:
        resp.headers.append("set-cookie", c)
    return resp


async def _identify(
    request: Request, settings: Settings, http: httpx.AsyncClient
) -> tuple[Principal | None, int | None, list[str]]:
    try:
        upstream = await http.get(
            settings.oauth2_auth_url,
            headers={"Cookie": request.headers.get("cookie", "")},
            timeout=settings.authz_timeout_s,
        )
    except httpx.HTTPError:
        log.exception("oauth2-proxy không gọi được")
        return None, 500, []

    cookies = upstream.headers.get_list("set-cookie")

    if upstream.status_code in (401, 403):
        return None, 401, cookies
    if upstream.status_code != 202:
        log.error("oauth2-proxy trả %s", upstream.status_code)
        return None, 500, cookies

    sub = upstream.headers.get("X-Auth-Request-User")
    if not sub:
        return None, 500, cookies
    principal = Principal(
        sub=sub,
        username=upstream.headers.get("X-Auth-Request-Preferred-Username", ""),
        email=upstream.headers.get("X-Auth-Request-Email", ""),
        groups=parse_groups(upstream.headers.get("X-Auth-Request-Groups")),
    )
    return principal, None, cookies


def _identity_headers(resp: Response, principal: Principal) -> None:
    resp.headers["X-Auth-Request-User"] = encode_header_value(principal.sub)
    resp.headers["X-Auth-Request-Email"] = encode_header_value(principal.email)
    resp.headers["X-Auth-Request-Preferred-Username"] = encode_header_value(principal.username)
    resp.headers["X-Auth-Request-Groups"] = encode_groups(principal.groups)


@router.get("/authz")
async def authz(
    request: Request,
    action: str | None = None,
    settings: Settings = Depends(get_settings),
    http: httpx.AsyncClient = Depends(get_http),
    pool=Depends(get_pool),
) -> Response:
    if not action or action not in ACTIONS:
        return Response(status_code=500)

    principal, status, cookies = await _identify(request, settings, http)
    if principal is None:
        return _with_cookies(Response(status_code=status), cookies)

    try:
        async with pool.acquire() as conn:
            policies = await policies_for(conn, principal.sub, principal.groups)
        decision = evaluate(policies, action)
    except Exception:
        log.exception("đánh giá policy lỗi")
        return _with_cookies(Response(status_code=500), cookies)

    if not decision.allowed:
        log.info(
            "deny action=%s sub=%s policy=%s statement=%s effect=%s",
            action, principal.sub, decision.policy, decision.statement, decision.effect,
        )
        return _with_cookies(Response(status_code=401), cookies)

    resp = Response(status_code=202)
    _identity_headers(resp, principal)
    return _with_cookies(resp, cookies)


@router.get("/authn")
async def authn(
    request: Request,
    settings: Settings = Depends(get_settings),
    http: httpx.AsyncClient = Depends(get_http),
) -> Response:
    principal, status, cookies = await _identify(request, settings, http)
    if principal is None:
        return _with_cookies(Response(status_code=status), cookies)
    resp = Response(status_code=202)
    _identity_headers(resp, principal)
    return _with_cookies(resp, cookies)
