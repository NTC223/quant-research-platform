from functools import lru_cache

import httpx
from jose import jwt

from app.core.config import get_settings

settings = get_settings()


@lru_cache(maxsize=1)
def _jwks() -> dict:
    return httpx.get(settings.keycloak_jwks_url, timeout=5.0).json()


def verify_keycloak_token(token: str) -> dict:
    return jwt.decode(
        token,
        _jwks(),
        algorithms=["RS256"],
        audience=settings.keycloak_client_id,
        issuer=settings.keycloak_issuer,
    )


def create_access_token(*args, **kwargs):
    raise NotImplementedError("Deprecated: Keycloak phát hành token")


def create_refresh_token(*args, **kwargs):
    raise NotImplementedError("Deprecated: Keycloak phát hành token")


def decode_token(*args, **kwargs):
    raise NotImplementedError("Deprecated: dùng verify_keycloak_token")


def verify_password(*args, **kwargs):
    raise NotImplementedError("Deprecated: mật khẩu do Keycloak quản lý")


def hash_password(*args, **kwargs):
    raise NotImplementedError("Deprecated: mật khẩu do Keycloak quản lý")
