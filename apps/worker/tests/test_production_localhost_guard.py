from __future__ import annotations

import pytest

from app.main import _is_loopback, kiem_localhost_fallback, settings


@pytest.fixture
def cai_dat_settings():
    goc = (
        settings.kafka_bootstrap_servers,
        settings.redis_url,
        settings.database_url,
        settings.aws_endpoint_url,
    )
    yield
    (
        settings.kafka_bootstrap_servers,
        settings.redis_url,
        settings.database_url,
        settings.aws_endpoint_url,
    ) = goc


@pytest.mark.parametrize(
    "value, mong_doi",
    [
        ("localhost", True),
        ("localhost:9092", True),
        ("127.0.0.1:5432", True),
        ("http://127.0.0.1:9000", True),
        ("http://[::1]:8080", True),
        ("kafka.platform.svc.cluster.local:9092", False),
        ("redis.platform.svc.cluster.local:6379", False),
        ("http://minio.data.svc.cluster.local:9000", False),
    ],
)
def test_is_loopback(value, mong_doi):
    assert _is_loopback(value) is mong_doi


def test_production_voi_tat_ca_cluster_local_thi_khoi_dong_duoc(cai_dat_settings):
    settings.kafka_bootstrap_servers = "my-cluster-kafka-bootstrap.kafka.svc.cluster.local:9092"
    settings.redis_url = "redis://redis.platform.svc.cluster.local:6379/0"
    settings.database_url = "postgresql://alpha:s3cr3t@postgres.platform.svc.cluster.local:5432/alpha_app"
    settings.aws_endpoint_url = "http://minio.data.svc.cluster.local:9000"

    kiem_localhost_fallback("production")


def test_production_voi_localhost_bao_loi_va_liet_ke_ten_bien(cai_dat_settings):
    settings.kafka_bootstrap_servers = "localhost:9092"
    settings.redis_url = "redis://redis.platform.svc.cluster.local:6379/0"
    settings.database_url = "postgresql://alpha:pw@localhost:5432/alpha_app"
    settings.aws_endpoint_url = "http://minio.data.svc.cluster.local:9000"

    with pytest.raises(ValueError) as e:
        kiem_localhost_fallback("production")

    msg = str(e.value)
    assert "KAFKA_BOOTSTRAP_SERVERS" in msg
    assert "DATABASE_URL" in msg
    assert "REDIS_URL" not in msg
    assert "AWS_ENDPOINT_URL" not in msg


def test_production_voi_127_dang_ipv4_thi_van_bi_bat(cai_dat_settings):
    settings.aws_endpoint_url = "http://127.0.0.1:9000"

    with pytest.raises(ValueError) as e:
        kiem_localhost_fallback("production")

    assert "AWS_ENDPOINT_URL" in str(e.value)


def test_production_voi_ipv6_loopback_thi_van_bi_bat(cai_dat_settings):
    settings.kafka_bootstrap_servers = "[::1]:9092"

    with pytest.raises(ValueError) as e:
        kiem_localhost_fallback("production")

    assert "KAFKA_BOOTSTRAP_SERVERS" in str(e.value)


@pytest.mark.parametrize("app_env", ["", "local", "development", "staging"])
def test_khong_phai_production_thi_guard_khong_hoat_dung(cai_dat_settings, app_env):
    settings.kafka_bootstrap_servers = "localhost:9092"
    settings.redis_url = "redis://localhost:6379/0"

    kiem_localhost_fallback(app_env)


def test_guard_kiem_ca_4_truong_khong_phai_chi_mot(cai_dat_settings):
    settings.kafka_bootstrap_servers = "localhost:9092"
    settings.redis_url = "redis://localhost:6379/0"
    settings.database_url = "postgresql://alpha:pw@localhost:5432/alpha_app"
    settings.aws_endpoint_url = "http://localhost:9000"

    with pytest.raises(ValueError) as e:
        kiem_localhost_fallback("production")

    msg = str(e.value)
    prefix = "must be set: "
    flagged = [field.strip() for field in msg.split(prefix)[1].split(",")]
    assert set(flagged) == {
        "KAFKA_BOOTSTRAP_SERVERS",
        "REDIS_URL",
        "DATABASE_URL",
        "AWS_ENDPOINT_URL",
    }

