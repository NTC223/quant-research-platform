from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.v1.endpoints.users import _client_duoc_tin
from app.core.config import get_settings
from app.db.pool import get_conn
from app.main import app, kiem_cua_hau_dev


def _log_gia():
    return SimpleNamespace(warning=lambda *a, **k: None)


@pytest.fixture
def cai_dat():
    get_settings.cache_clear()
    s = get_settings()
    goc = (s.dev_trust_identity_header, s.environment, s.dev_trust_client_cidrs)
    yield s
    (s.dev_trust_identity_header, s.environment, s.dev_trust_client_cidrs) = goc
    get_settings.cache_clear()


def test_lop1_tu_choi_khoi_dong_khi_co_bat_ngoai_development(cai_dat):
    cai_dat.dev_trust_identity_header = True
    cai_dat.environment = "production"

    with pytest.raises(RuntimeError) as e:
        kiem_cua_hau_dev(cai_dat, _log_gia())

    assert "production" in str(e.value)


def test_lop1_cho_khoi_dong_khi_dung_development(cai_dat):
    cai_dat.dev_trust_identity_header = True
    cai_dat.environment = "development"

    kiem_cua_hau_dev(cai_dat, _log_gia())


def test_lop3_co_bat_thi_phai_co_log_warning(cai_dat):
    cai_dat.dev_trust_identity_header = True
    cai_dat.environment = "development"
    da_ghi = []
    log = SimpleNamespace(warning=lambda *a, **k: da_ghi.append((a, k)))

    kiem_cua_hau_dev(cai_dat, log)

    assert len(da_ghi) == 1, "cờ bật mà không có WARNING nào -- nó đang chạy lặng lẽ"


def test_co_tat_thi_khong_kiem_gi_va_khong_log(cai_dat):
    cai_dat.dev_trust_identity_header = False
    cai_dat.environment = "production"
    da_ghi = []
    log = SimpleNamespace(warning=lambda *a, **k: da_ghi.append(1))

    kiem_cua_hau_dev(cai_dat, log)

    assert da_ghi == []


@pytest.mark.parametrize(
    "ip, cidrs, mong_doi",
    [
        ("127.0.0.1", "127.0.0.1/32,::1/128", True),
        ("::1", "127.0.0.1/32,::1/128", True),
        ("192.168.1.5", "127.0.0.1/32,::1/128", False),
        ("172.19.0.1", "127.0.0.1/32,::1/128", False),
        ("172.19.0.1", "127.0.0.1/32,172.19.0.0/16", True),
        (None, "127.0.0.1/32", False),
        ("khong-phai-ip", "127.0.0.1/32", False),
        ("127.0.0.1", "cidr-viet-sai", False),
        ("127.0.0.1", "", False),
    ],
)
def test_lop2_kiem_cidr(ip, cidrs, mong_doi):
    assert _client_duoc_tin(ip, cidrs) is mong_doi


async def _goi_me(conn, client_ip: str, header: dict | None):
    async def override_get_conn():
        yield conn

    app.dependency_overrides[get_conn] = override_get_conn
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app, client=(client_ip, 123)),
            base_url="http://test",
        ) as ac:
            return await ac.get("/api/v1/auth/me", headers=header or {})
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_co_tat_gui_header_danh_tinh_van_401(conn, cai_dat):
    cai_dat.dev_trust_identity_header = False

    resp = await _goi_me(conn, "127.0.0.1", {"X-Dev-Identity": "cong"})

    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_co_bat_client_trong_dai_thi_nhan_danh_tinh(conn, cai_dat):
    cai_dat.dev_trust_identity_header = True
    cai_dat.environment = "development"

    resp = await _goi_me(conn, "127.0.0.1", {"X-Dev-Identity": "cong"})

    assert resp.status_code == 200
    assert resp.json()["username"] == "cong"


@pytest.mark.asyncio
async def test_co_bat_nhung_client_ngoai_dai_thi_401(conn, cai_dat):
    cai_dat.dev_trust_identity_header = True
    cai_dat.environment = "development"

    resp = await _goi_me(conn, "192.168.1.5", {"X-Dev-Identity": "cong"})

    assert resp.status_code == 401
