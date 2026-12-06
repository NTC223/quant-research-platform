import pytest
import pytest_asyncio
from httpx import AsyncClient


import sys
from pathlib import Path
if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))
from conftest import make_test_token


async def get_auth_headers(client: AsyncClient = None) -> dict:
    token = make_test_token(
        sub="alpha-user-sub",
        email="alpha@example.com",
        username="alphauser",
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_create_alpha(client: AsyncClient):
    headers = await get_auth_headers(client)

    response = await client.post(
        "/api/v1/alphas/",
        json={
            "name": "My First Alpha",
            "description": "A simple alpha",
            "code": {"type": "expression", "value": "close / open - 1"},
            "raw_code": "close / open - 1",
            "tags": ["momentum", "daily"],
        },
        headers=headers,
    )

    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "My First Alpha"
    assert data["status"] == "draft"
    assert "id" in data


@pytest.mark.asyncio
async def test_list_alphas(client: AsyncClient):
    headers = await get_auth_headers(client)

    await client.post(
        "/api/v1/alphas/",
        json={
            "name": "Test Alpha",
            "code": {"type": "expression", "value": "close"},
            "raw_code": "close",
        },
        headers=headers,
    )

    response = await client.get("/api/v1/alphas/", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert "items" in data
    assert "total" in data
    assert len(data["items"]) >= 1


@pytest.mark.asyncio
async def test_list_alphas_submitted_filter(authed_client: AsyncClient, conn):
    r1 = await authed_client.post(
        "/api/v1/alphas/",
        json={"name": "Chua submit", "code": {"type": "expression", "value": "close"}, "raw_code": "close"},
    )
    r2 = await authed_client.post(
        "/api/v1/alphas/",
        json={"name": "Da submit", "code": {"type": "expression", "value": "open"}, "raw_code": "open"},
    )
    alpha2_id = r2.json()["id"]

    r2_id = await conn.fetchval(
        "insert into alpha_runs (alpha_id, trigger_type, status) "
        "values ($1, 'manual', 'success') returning id",
        alpha2_id,
    )
    await conn.execute(
        "insert into research.alpha_submission (alpha_id, submitted_at, job_id, is_run_id, stage, updated_at) "
        "values ($1, now(), gen_random_uuid(), $2, 'is', now())",
        alpha2_id, r2_id,
    )

    resp_submitted = await authed_client.get("/api/v1/alphas/", params={"submitted": "true"})
    assert resp_submitted.status_code == 200
    names_submitted = {item["name"] for item in resp_submitted.json()["items"]}
    assert "Da submit" in names_submitted
    assert "Chua submit" not in names_submitted

    resp_unsubmitted = await authed_client.get("/api/v1/alphas/", params={"submitted": "false"})
    assert resp_unsubmitted.status_code == 200
    names_unsubmitted = {item["name"] for item in resp_unsubmitted.json()["items"]}
    assert "Chua submit" in names_unsubmitted
    assert "Da submit" not in names_unsubmitted


@pytest.mark.asyncio
async def test_update_alpha(client: AsyncClient):
    headers = await get_auth_headers(client)

    create_response = await client.post(
        "/api/v1/alphas/",
        json={
            "name": "Original Name",
            "code": {"type": "expression", "value": "close"},
            "raw_code": "close",
        },
        headers=headers,
    )
    alpha_id = create_response.json()["id"]

    response = await client.patch(
        f"/api/v1/alphas/{alpha_id}",
        json={"name": "Updated Name"},
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Updated Name"


@pytest.mark.asyncio
async def test_delete_alpha(client: AsyncClient):
    headers = await get_auth_headers(client)

    create_response = await client.post(
        "/api/v1/alphas/",
        json={
            "name": "To Delete",
            "code": {"type": "expression", "value": "close"},
            "raw_code": "close",
        },
        headers=headers,
    )
    alpha_id = create_response.json()["id"]

    response = await client.delete(f"/api/v1/alphas/{alpha_id}", headers=headers)
    assert response.status_code == 405


@pytest.mark.asyncio
async def test_alpha_unauthorized(client: AsyncClient):
    response = await client.get("/api/v1/alphas/")
    assert response.status_code == 401


@pytest_asyncio.fixture
async def user_info(conn):
    from app.db.users import upsert_user_from_claims
    claims = {
        "sub": "user-a-sub",
        "email": "user_a@example.com",
        "preferred_username": "user_a",
        "email_verified": True,
    }
    user = await upsert_user_from_claims(conn, claims)
    token = make_test_token(
        sub=claims["sub"],
        email=claims["email"],
        username=claims["preferred_username"],
    )
    return user.id, {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture
async def user_id(user_info) -> int:
    return user_info[0]


@pytest_asyncio.fixture
async def user_headers(user_info) -> dict:
    return user_info[1]


@pytest_asyncio.fixture
async def other_user_info(conn):
    from app.db.users import upsert_user_from_claims
    claims = {
        "sub": "user-b-sub",
        "email": "user_b@example.com",
        "preferred_username": "user_b",
        "email_verified": True,
    }
    user = await upsert_user_from_claims(conn, claims)
    token = make_test_token(
        sub=claims["sub"],
        email=claims["email"],
        username=claims["preferred_username"],
    )
    return user.id, {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture
async def other_user_id(other_user_info) -> int:
    return other_user_info[0]


@pytest_asyncio.fixture
async def other_user_headers(other_user_info) -> dict:
    return other_user_info[1]


@pytest.mark.asyncio
async def test_list_alphas_mac_dinh_chi_tra_alpha_cua_chinh_minh(
    client, user_headers, other_user_headers
):
    await client.post(
        "/api/v1/alphas/",
        json={"name": "alpha cua A", "raw_code": "close"},
        headers=user_headers,
    )
    await client.post(
        "/api/v1/alphas/",
        json={"name": "alpha cua B", "raw_code": "open"},
        headers=other_user_headers,
    )

    resp = await client.get("/api/v1/alphas/", headers=user_headers)

    assert resp.status_code == 200
    names = [i["name"] for i in resp.json()["items"]]
    assert "alpha cua A" in names
    assert "alpha cua B" not in names


@pytest.mark.asyncio
async def test_khong_the_doc_alpha_nguoi_khac_bang_owner_id_tuong_minh(
    client, user_headers, other_user_id
):
    resp = await client.get(
        "/api/v1/alphas/", params={"owner_id": other_user_id}, headers=user_headers
    )

    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_owner_id_tro_ve_chinh_minh_van_duoc_phep(client, user_headers, user_id):
    resp = await client.get(
        "/api/v1/alphas/", params={"owner_id": user_id}, headers=user_headers
    )

    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_khong_the_doc_alpha_nguoi_khac_theo_id(client, user_headers, other_user_headers):
    created = await client.post(
        "/api/v1/alphas/",
        json={"name": "alpha rieng cua B", "raw_code": "open"},
        headers=other_user_headers,
    )
    alpha_id = created.json()["id"]

    resp = await client.get(f"/api/v1/alphas/{alpha_id}", headers=user_headers)

    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_chu_so_huu_van_doc_duoc_alpha_cua_minh_theo_id(client, user_headers):
    created = await client.post(
        "/api/v1/alphas/",
        json={"name": "alpha cua A theo id", "raw_code": "close"},
        headers=user_headers,
    )
    alpha_id = created.json()["id"]

    resp = await client.get(f"/api/v1/alphas/{alpha_id}", headers=user_headers)

    assert resp.status_code == 200
    assert resp.json()["name"] == "alpha cua A theo id"


@pytest.mark.asyncio
async def test_sap_xep_theo_ten_tang_dan(client, user_headers):
    for ten in ["zeta", "alpha", "mu"]:
        await client.post(
            "/api/v1/alphas/",
            json={"name": ten, "raw_code": "close"},
            headers=user_headers,
        )

    resp = await client.get(
        "/api/v1/alphas/", params={"sort": "name", "order": "asc"}, headers=user_headers
    )

    assert resp.status_code == 200
    names = [i["name"] for i in resp.json()["items"]]
    assert names == sorted(names)


@pytest.mark.asyncio
async def test_tim_kiem_theo_ten_khong_phan_biet_hoa_thuong(client, user_headers):
    await client.post(
        "/api/v1/alphas/",
        json={"name": "Momentum Reversal", "raw_code": "close"},
        headers=user_headers,
    )

    resp = await client.get("/api/v1/alphas/", params={"q": "momentum"}, headers=user_headers)

    assert resp.status_code == 200
    names = [i["name"] for i in resp.json()["items"]]
    assert "Momentum Reversal" in names


@pytest.mark.asyncio
async def test_tim_kiem_anh_huong_ca_total_khong_chi_items(client, user_headers):
    await client.post(
        "/api/v1/alphas/",
        json={"name": "chuoi-rat-hiem-abcxyz", "raw_code": "close"},
        headers=user_headers,
    )

    resp = await client.get(
        "/api/v1/alphas/", params={"q": "chuoi-rat-hiem-abcxyz"}, headers=user_headers
    )

    body = resp.json()
    assert body["total"] == len(body["items"]) == 1


@pytest.mark.asyncio
async def test_sort_khong_hop_le_bi_tu_choi_khong_lot_vao_sql(client, user_headers):
    resp = await client.get(
        "/api/v1/alphas/", params={"sort": "name; drop table alphas"}, headers=user_headers
    )

    assert resp.status_code == 422


