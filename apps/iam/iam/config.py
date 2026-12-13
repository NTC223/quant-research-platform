from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="IAM_")

    database_url: str
    keycloak_base_url: str
    keycloak_realm: str = "internal"
    keycloak_client_id: str = "iam-admin"
    keycloak_client_secret: str
    oauth2_auth_url: str
    authz_timeout_s: float = 3.0
    db_pool_min_size: int = 1
    db_pool_max_size: int = 4

    health_cache_seconds: float = 15
    health_wake_grace_seconds: float = 300
    health_http_timeout_seconds: float = 3
    health_url_gitlab: str = "https://gitlab.sunstack.org/api/v4/version"
    health_url_rancher: str = "https://192.168.145.94/ping"
    health_url_teleport: str = "https://teleport.sunstack.org/webapi/ping"
    health_k8s_host: str = "https://kubernetes.default.svc"
    health_sa_dir: str = "/var/run/secrets/kubernetes.io/serviceaccount"
