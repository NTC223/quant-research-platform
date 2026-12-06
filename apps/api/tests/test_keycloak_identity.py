import pytest
import pytest_asyncio

from app.db.users import upsert_user_from_claims


@pytest_asyncio.fixture
async def db_conn(conn):
    return conn


@pytest.mark.asyncio
async def test_jit_tao_dong_moi_cho_sub_chua_tung_thay(db_conn):
    claims = {"sub": "kc-abc-123", "email": "a@b.c", "preferred_username": "nguoi_a"}

    user = await upsert_user_from_claims(db_conn, claims)

    assert user.id > 0
    assert user.keycloak_id == "kc-abc-123"
    assert user.email == "a@b.c"


@pytest.mark.asyncio
async def test_jit_goi_hai_lan_khong_tao_hai_dong(db_conn):
    claims = {"sub": "kc-dup", "email": "d@e.f", "preferred_username": "trung"}

    first = await upsert_user_from_claims(db_conn, claims)
    second = await upsert_user_from_claims(db_conn, claims)

    assert first.id == second.id
    count = await db_conn.fetchval(
        "select count(*) from users where keycloak_id = $1", "kc-dup"
    )
    assert count == 1


@pytest.mark.asyncio
async def test_doi_email_ben_keycloak_cap_nhat_theo_khong_tao_dong_moi(db_conn):
    await upsert_user_from_claims(
        db_conn, {"sub": "kc-mail", "email": "cu@x.y", "preferred_username": "m"}
    )
    user = await upsert_user_from_claims(
        db_conn, {"sub": "kc-mail", "email": "moi@x.y", "preferred_username": "m"}
    )

    assert user.email == "moi@x.y"
    count = await db_conn.fetchval(
        "select count(*) from users where keycloak_id = $1", "kc-mail"
    )
    assert count == 1


@pytest.mark.asyncio
async def test_dang_ky_lai_cung_email_voi_sub_moi_khi_email_da_xac_minh(db_conn):
    old = await upsert_user_from_claims(
        db_conn,
        {"sub": "kc-cu", "email": "z@z.z", "preferred_username": "z", "email_verified": True},
    )

    new = await upsert_user_from_claims(
        db_conn,
        {"sub": "kc-moi", "email": "z@z.z", "preferred_username": "z", "email_verified": True},
    )

    assert new.id == old.id
    assert new.keycloak_id == "kc-moi"


@pytest.mark.asyncio
async def test_dang_ky_lai_cung_email_nhung_CHUA_xac_minh_thi_bi_tu_choi(db_conn):
    await upsert_user_from_claims(
        db_conn,
        {"sub": "kc-a", "email": "q@q.q", "preferred_username": "q", "email_verified": True},
    )

    with pytest.raises(PermissionError):
        await upsert_user_from_claims(
            db_conn,
            {"sub": "kc-b", "email": "q@q.q", "preferred_username": "q", "email_verified": False},
        )
