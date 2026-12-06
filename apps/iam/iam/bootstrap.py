from __future__ import annotations

import argparse
import asyncio

import asyncpg

from iam import store
from iam.config import Settings
from iam.keycloak import KeycloakAdmin

ACTOR = "bootstrap"


async def bootstrap(kc, conn, username: str, email: str, *, first_name: str = "", last_name: str = "") -> str | None:
    existing = next((u for u in await kc.list_users() if u.get("username", "").lower() == username.lower()), None)
    if existing is None:
        uid, password = await kc.create_user(username, email, first_name, last_name)
    else:
        uid, password = existing["id"], None
    async with conn.transaction():
        await store.attach(conn, "AdministratorAccess", "user", uid)
        await store.audit(
            conn, ACTOR, ACTOR, "Bootstrap", f"user:{uid}", None,
            {"username": username, "policy": "AdministratorAccess", "created": password is not None},
        )
    return password


async def main(argv: list[str] | None = None, *, kc=None, connect=None) -> None:
    parser = argparse.ArgumentParser(prog="python -m iam.bootstrap", description="Tạo admin IAM đầu tiên (idempotent)")
    parser.add_argument("--username", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--first-name", default="")
    parser.add_argument("--last-name", default="")
    args = parser.parse_args(argv)

    owned_kc, owns_conn = None, connect is None
    if kc is None or connect is None:
        settings = Settings()
        if kc is None:
            kc = owned_kc = KeycloakAdmin(
                settings.keycloak_base_url,
                settings.keycloak_realm,
                settings.keycloak_client_id,
                settings.keycloak_client_secret,
            )
        if connect is None:
            async def connect():
                return await asyncpg.connect(settings.database_url)

    conn = await connect()
    try:
        await store.migrate(conn)
        password = await bootstrap(
            kc, conn, args.username, args.email, first_name=args.first_name, last_name=args.last_name
        )
    finally:
        if owns_conn:
            await conn.close()
        if owned_kc is not None:
            await owned_kc.aclose()

    print(f"temporary_password: {password}" if password else "user đã có — giữ mật khẩu cũ")


if __name__ == "__main__":
    asyncio.run(main())
