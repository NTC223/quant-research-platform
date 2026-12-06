from __future__ import annotations

import pytest

from app.core.config import _is_loopback, get_settings


@pytest.fixture
def cai_dat():
    get_settings.cache_clear()
    s = get_settings()
    goc = (
        s.environment,
        s.database_url,
        s.redis_url,
        s.kafka_bootstrap_servers,
        s.s3_endpoint,
        s.keycloak_url,
    )
    yield s
    (
        s.environment,
        s.database_url,
        s.redis_url,
        s.kafka_bootstrap_servers,
        s.s3_endpoint,
        s.keycloak_url,
    ) = goc
    get_settings.cache_clear()


@pytest.mark.parametrize(
    "value, mong_doi",
    [
        ("localhost", True),
        ("localhost:9092", True),
        ("postgresql+asyncpg://alpha:pw@localhost:5432/x", True),
        ("127.0.0.1", True),
        ("127.0.0.1:5432", True),
        ("http://127.0.0.1:9000", True),
        ("::1", True),
        ("http://[::1]:8080", True),
        ("http://::1:8080", True),
        ("postgres.platform.svc.cluster.local", False),
        ("alpha-kafka.kafka.svc.cluster.local:9092", False),
        ("http://keycloak.auth.svc.cluster.local:8080", False),
        ("minio.data.svc.cluster.local", False),
    ],
)
def test_is_loopback_nhan_dung_ba_dang_loopback_va_bo_qua_cluaster_local(value, mong_doi):
    assert _is_loopback(value) is mong_doi


def test_production_voi_tat_ca_service_name_thi_khoi_dong_duoc(cai_dat):
    cai_dat.environment = "production"
    cai_dat.database_url = "postgresql+asyncpg://alpha:s3cr3t@postgres.platform.svc.cluster.local:5432/alpha_app"
    cai_dat.redis_url = "redis://redis.platform.svc.cluster.local:6379/0"
    cai_dat.kafka_bootstrap_servers = "my-cluster-kafka-bootstrap.kafka.svc.cluster.local:9092"
    cai_dat.s3_endpoint = "http://minio.data.svc.cluster.local:9000"
    cai_dat.keycloak_url = "http://keycloak.auth.svc.cluster.local:8080"

    cai_dat._kiem_localhost_fallback()


def test_production_voi_localhost_bao_loi_va_liet_ke_ten_bien(cai_dat):
    cai_dat.environment = "production"
    cai_dat.database_url = "postgresql+asyncpg://alpha:pw@localhost:5432/alpha_app"
    cai_dat.redis_url = "redis://redis.platform.svc.cluster.local:6379/0"
    cai_dat.kafka_bootstrap_servers = "localhost:9092"
    cai_dat.s3_endpoint = "http://minio.data.svc.cluster.local:9000"
    cai_dat.keycloak_url = "http://keycloak.auth.svc.cluster.local:8080"

    with pytest.raises(ValueError) as e:
        cai_dat._kiem_localhost_fallback()

    msg = str(e.value)
    assert "API_DATABASE_URL" in msg
    assert "API_KAFKA_BOOTSTRAP_SERVERS" in msg
    assert "API_REDIS_URL" not in msg
    assert "API_S3_ENDPOINT" not in msg
    assert "API_KEYCLOAK_URL" not in msg


def test_production_voi_127_dang_ipv4_thi_van_bi_bat(cai_dat):
    cai_dat.environment = "production"
    cai_dat.database_url = "postgresql+asyncpg://alpha:pw@127.0.0.1:5432/alpha_app"

    with pytest.raises(ValueError) as e:
        cai_dat._kiem_localhost_fallback()

    assert "API_DATABASE_URL" in str(e.value)


def test_production_voi_ipv6_loopback_thi_van_bi_bat(cai_dat):
    cai_dat.environment = "production"
    cai_dat.keycloak_url = "http://[::1]:8080"

    with pytest.raises(ValueError) as e:
        cai_dat._kiem_localhost_fallback()

    assert "API_KEYCLOAK_URL" in str(e.value)


@pytest.mark.parametrize("env", ["local", "development", "staging"])
def test_khong_phai_production_thi_guard_khong_hoat_dong(cai_dat, env):
    cai_dat.environment = env
    cai_dat.database_url = "postgresql+asyncpg://alpha:pw@localhost:5432/alpha_app"
    cai_dat.redis_url = "redis://localhost:6379/0"

    cai_dat._kiem_localhost_fallback()


def test_model_post_init_thuc_su_goi_guard(cai_dat):
    cai_dat.environment = "production"
    cai_dat.database_url = "postgresql+asyncpg://alpha:pw@localhost:5432/alpha_app"
    cai_dat.redis_url = "redis://redis.platform.svc.cluster.local:6379/0"
    cai_dat.kafka_bootstrap_servers = "kafka.platform.svc.cluster.local:9092"
    cai_dat.s3_endpoint = "http://minio.data.svc.cluster.local:9000"
    cai_dat.keycloak_url = "http://keycloak.auth.svc.cluster.local:8080"

    Settings = type(cai_dat)
    with pytest.raises(ValueError) as e:
        moi = Settings.model_construct(
            environment=cai_dat.environment,
            database_url=cai_dat.database_url,
            redis_url=cai_dat.redis_url,
            kafka_bootstrap_servers=cai_dat.kafka_bootstrap_servers,
            s3_endpoint=cai_dat.s3_endpoint,
            keycloak_url=cai_dat.keycloak_url,
        )
        moi.model_post_init(None)

    assert "API_DATABASE_URL" in str(e.value)
    assert "API_REDIS_URL" not in str(e.value)
