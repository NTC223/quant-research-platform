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
