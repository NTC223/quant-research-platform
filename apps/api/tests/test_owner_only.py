import sys
from pathlib import Path
if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))

import pytest
from httpx import AsyncClient

from conftest import make_test_token
from app.db.users import upsert_user_from_claims


@pytest.mark.asyncio
async def test_non_owner_gets_403(client: AsyncClient, conn):
    claims_a = {
        "sub": "owner-a-sub",
        "email": "owner-a@example.com",
        "preferred_username": "ownera",
        "email_verified": True,
    }
    user_a = await upsert_user_from_claims(conn, claims_a)
    token_a = make_test_token(sub=claims_a["sub"], email=claims_a["email"], username=claims_a["preferred_username"])
    headers_a = {"Authorization": f"Bearer {token_a}"}

    claims_b = {
        "sub": "non-owner-b-sub",
        "email": "non-owner-b@example.com",
        "preferred_username": "userb",
        "email_verified": True,
        "roles": ["admin"],
    }
    user_b = await upsert_user_from_claims(conn, claims_b)
    token_b = make_test_token(sub=claims_b["sub"], email=claims_b["email"], username=claims_b["preferred_username"], roles=["admin"])
    headers_b = {"Authorization": f"Bearer {token_b}"}

    created = await client.post(
        "/api/v1/alphas/",
        json={"name": "Alpha A", "raw_code": "close"},
        headers=headers_a,
    )
    assert created.status_code == 201
    alpha_id = created.json()["id"]

    resp_get = await client.get(f"/api/v1/alphas/{alpha_id}", headers=headers_b)
    assert resp_get.status_code == 403

    resp_patch = await client.patch(
        f"/api/v1/alphas/{alpha_id}",
        json={"name": "Hacked by B"},
        headers=headers_b,
    )
    assert resp_patch.status_code == 403

    resp_del = await client.delete(f"/api/v1/alphas/{alpha_id}", headers=headers_b)
    assert resp_del.status_code == 405
