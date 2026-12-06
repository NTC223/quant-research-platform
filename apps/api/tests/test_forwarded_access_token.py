import pytest
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.v1.endpoints.users import bearer_credentials

app = FastAPI()


@app.get("/tok")
async def _tok(c=Depends(bearer_credentials)):
    return {"scheme": c.scheme if c else None, "token": c.credentials if c else None}


async def _get(headers):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as ac:
        return (await ac.get("/tok", headers=headers)).json()


@pytest.mark.asyncio
async def test_doc_token_tu_header_oauth2_proxy_khi_khong_co_authorization():
    assert await _get({"X-Auth-Request-Access-Token": "tok-proxy"}) == {"scheme": "Bearer", "token": "tok-proxy"}


@pytest.mark.asyncio
async def test_header_oauth2_proxy_thang_authorization():
    r = await _get({"X-Auth-Request-Access-Token": "tok-proxy", "Authorization": "Bearer tok-client"})
    assert r["token"] == "tok-proxy"


@pytest.mark.asyncio
async def test_khong_co_header_proxy_thi_dung_authorization():
    assert await _get({"Authorization": "Bearer tok-client"}) == {"scheme": "Bearer", "token": "tok-client"}


@pytest.mark.asyncio
async def test_header_proxy_rong_thi_dung_authorization():
    r = await _get({"X-Auth-Request-Access-Token": "", "Authorization": "Bearer tok-client"})
    assert r["token"] == "tok-client"


@pytest.mark.asyncio
async def test_khong_co_gi_thi_none():
    assert await _get({}) == {"scheme": None, "token": None}
