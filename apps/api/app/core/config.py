import logging
from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

log = logging.getLogger(__name__)


_LOOPBACK_MARKERS = ("localhost", "127.0.0.1", "[::1]", "::1")


def _is_loopback(value: str) -> bool:
    return any(m in value for m in _LOOPBACK_MARKERS)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        env_prefix="API_",
        extra="ignore",
    )

    app_name: str = "Alpha Platform API"
    app_version: str = "0.1.0"
    debug: bool = False
    environment: Literal["local", "development", "staging", "production"] = "local"

    pool_dag_only: bool = False

    host: str = "0.0.0.0"
    port: int = 8000
    reload: bool = False

    cors_origins: list[str] = [
        "http://localhost:3000",
        "http://localhost:3001",
    ]

    database_url: str = "postgresql+asyncpg://alpha:alpha_password@localhost:5432/alpha_app"
    database_pool_size: int = 20
    database_max_overflow: int = 10

    database_url_sync: str = "postgresql://alpha:alpha_password@localhost:5432/alpha_app"

    pg_host: str = "localhost"
    pg_port: int = 5432
    pg_database: str = "alpha_app"
    pg_user: str = "alpha"
    pg_password: str = "alpha_password"

    partition_maintenance_script: str = ""
    partition_maintenance_dry_run: bool = False

    iceberg_rest_url: str = "http://iceberg-rest:8181"
    iceberg_rest_token: str = ""

    s3_endpoint: str = "localhost:9000"
    s3_access_key: str = "minio_admin"
    s3_secret_key: str = "minio_password"
    s3_secure: bool = False
    community_uploads_bucket: str = "community-uploads"
    request_attachments_bucket: str = "request-attachments"

    support_email: str = "nth.cong.2004@gmail.com"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    public_base_url: str = "http://localhost:8080"

    redis_url: str = "redis://localhost:6379/0"

    kafka_bootstrap_servers: str = "localhost:9092"
    kafka_topic_jobs_created: str = "simulation.jobs.created"
    kafka_topic_jobs_progress: str = "simulation.jobs.progress"
    kafka_topic_jobs_completed: str = "simulation.jobs.completed"
    kafka_topic_jobs_failed: str = "simulation.jobs.failed"
    kafka_topic_submission_jobs: str = "submission.jobs"
    kafka_topic_self_correlation_jobs: str = "simulation.self_correlation.jobs"
    kafka_client_id: str = "alpha-platform-api"
    kafka_security_protocol: str = ""
    kafka_sasl_mechanism: str = "SCRAM-SHA-512"
    kafka_sasl_username: str = ""
    kafka_sasl_password: str = ""

    keycloak_url: str = "http://localhost:8080"
    keycloak_realm: str = "alpha-platform"
    keycloak_issuer: str = "http://localhost:8080/auth/realms/data-platform"
    keycloak_jwks_url: str = (
        "http://keycloak:8080/auth/realms/data-platform/protocol/openid-connect/certs"
    )
    keycloak_client_id: str = "alpha-web"
    keycloak_client_secret: str | None = None

    keycloak_internal_base_url: str = "http://keycloak:8080"
    keycloak_http_relative_path: str = "/auth"

    dev_trust_identity_header: bool = False

    dev_trust_client_cidrs: str = "127.0.0.1/32,::1/128"
    dev_identity_header: str = "X-Dev-Identity"

    sentry_dsn: str | None = None
    sentry_environment: str = "development"

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def is_development(self) -> bool:
        return self.environment in ("local", "development")

    def model_post_init(self, *args, **kwargs) -> None:
        self._kiem_localhost_fallback()

    def _kiem_localhost_fallback(self) -> None:
        if not self.is_production:
            return
        localhost_fields = []
        if _is_loopback(self.database_url):
            localhost_fields.append("API_DATABASE_URL")
        if _is_loopback(self.redis_url):
            localhost_fields.append("API_REDIS_URL")
        if _is_loopback(self.kafka_bootstrap_servers):
            localhost_fields.append("API_KAFKA_BOOTSTRAP_SERVERS")
        if _is_loopback(self.s3_endpoint):
            localhost_fields.append("API_S3_ENDPOINT")
        if _is_loopback(self.keycloak_url):
            localhost_fields.append("API_KEYCLOAK_URL")
        if localhost_fields:
            log.critical(
                "config.production_localhost_fallback: Production environment is using "
                "localhost defaults. Set these env vars before starting: %s",
                ", ".join(localhost_fields),
                extra={"missing_env_vars": localhost_fields},
            )
            raise ValueError(
                f"Production config error: the following env vars must be set: "
                f"{', '.join(localhost_fields)}"
            )


@lru_cache
def get_settings() -> Settings:
    return Settings()
