import asyncio
import os
import time
from collections.abc import AsyncGenerator
from typing import Generator

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from jose import jwk, jwt

from app.core.config import get_settings
from app.db.pool import get_conn
from app.main import app

settings = get_settings()

_TEST_PRIVATE_PEM = (
    "-----BEGIN PRIVATE KEY-----\n"
    "MIIEvgIBADANBgkqhkiG9w0BAQEFAASCBKgwggSkAgEAAoIBAQCuEwwv9LhDdyj4\n"
    "Gho2bgaVerDOaT2bi//smsfR3w572mXXc38+V1bspmxTfSke4ZnWv8pJqdP7mLIa\n"
    "jv8/lX70eWUXGi/oPu9kTN8L4xjMvVlNcHNR/nTW+iR37Fsw/J/9NWn09v+kM+8T\n"
    "W7lAQ5KQEMMIGLtyVla859yGXD5TEt2Ag/Nf0kPhd0/e/5iIHtGQ2DC4JOo9pDzp\n"
    "MVfGPJMUbgMHgXLEMWduZX/kMhgQfYUFxUzVDNGsdpcoy2vFvPB9FG/V3Wkj32SP\n"
    "4u+OFQVrelPKMk4TeXKM29FHcx23vPdcdRfCsMWhdF2IOBF+lKFaAWaXOxeAuuIO\n"
    "R+O+fojfAgMBAAECggEABjS+o/0NDrayWroPgi5FBNJFeG5vGFsS6jwQcK6LpSXB\n"
    "qL9A45eYjUJXrVhSfXvckLfwvdSUrq0geGrttbYeOxgS3xJ7b8PCpChLcXCMw0vi\n"
    "4axnKB6yyrFLWI0wKRxwlcXwO6AMuC1z0hRck+p00LcQRPsgv7BNUlnP1mh2fl6o\n"
    "QorDjF3NThAwaq8RL8erfvC6uFet2SO9zmieDsXQYzfOT0TdoOFNCFciuZ2UG02n\n"
    "UhIVO0LaXF3fue7dhRfVyx4/1ApeIISXL38ZPBm8HECgHk3o3EWwj3W9juznInz7\n"
    "jVOrBCu3kpUw4RzTf4/PT65OU85SScI7CpHrJlVsqQKBgQDUI+l9HwVjGk6TUJK/\n"
    "rjZW+OXVF+6KL5K3vzXPVTE0rDrLpoMOs6nnEt4fe3LswNuqgn85SG81bzlCg3U5\n"
    "ASvOTjK0pXI33WZdxfPhZO1KmYoRckYFKqntqF3v+1bM2g2gCNUy5oBeZF8MW7LU\n"
    "uPXz/sE1pXC4iEkZ2OTAA1gu+QKBgQDSEGXcTJhSk5vya/f0bHfCrPVofe3udI6m\n"
    "ZpSnkfug6Osef9E00JsDffgAuxtYIualrXeRIOdHoWldpsBDURnGNTtcmi7NsVSE\n"
    "1aBOnki9nYpSkRz3+a2gfJcwDon8BPOKkcdo2XqpfjDuiBhDI5fl5LAcjZOT78lm\n"
    "05q4VEJ0lwKBgQCIMrZJWo0+3zjrY6OT5OmGVS5Z7Y98sKZlyiFmB7AbvSfScAlc\n"
    "ewTuEjMBy2QxlHBzvGyp/lNH3yzIA1ZTTuks/w+W41G9hCugsOKvJvkiGAmIwfEq\n"
    "iAWpS5tj494Kj0SIJqOallp8P7y2VnkuEcH28Oxi4ODJ2NX1/kZ+8KbBIQKBgQCr\n"
    "ryFBMwzPeLrdICcwirI61tdgBoQ+/t5T28UlS6fHtHXtoHOg4dm/ueXG2yWXHDc8\n"
    "M5FkeOrt3VtbYl0C57bUC0+v+IfGL2evhVWWy8ER0D9sChQOC+8/GnUKnudhpb5S\n"
    "g6Dh7dVVz8A4Q9zoip+sEgNp4sA6CaGmu81ZV+xUkwKBgC1CTvD46tOGvwasV21q\n"
    "R9rkAuFnh+VWbMEfkjJ0rdRiR+PHFY4y1weOyqafAO0yon3TGdfy6EQDNQ0dmOfm\n"
    "7GgOOQjPjw2tCyKNVWfTrn/VNux+ZuvbDIo0PYupZBOemalXmTgQipucMu56cYKW\n"
    "rfVScQ1EEL80Ss2LLmXEjg4C\n"
    "-----END PRIVATE KEY-----\n"
)

_TEST_JWK = jwk.RSAKey(algorithm="RS256", key=_TEST_PRIVATE_PEM).public_key().to_dict()
_TEST_JWK["kid"] = "test-key-id"
TEST_JWKS = {"keys": [_TEST_JWK]}

_OTHER_PRIVATE_PEM = (
    "-----BEGIN PRIVATE KEY-----\n"
    "MIIEvgIBADANBgkqhkiG9w0BAQEFAASCBKgwggSkAgEAAoIBAQDFZcHX6Atfm2Uh\n"
    "/51L2XKaOSX8rLuhu7Rw0NgzhjthXK7aeRsAp+o8JvlnBaPnMQIJX/NQcJ+fcffe\n"
    "oAzMnckoLAjxPZ7QQRIwVBAKhHY0ZZ/g/tNrLgzdZHl9ymGUPpy9m2SIQjFQQITP\n"
    "0xnWkOfsuVSzmQOwXCG2bFASPAxzhy93NtG3oOFBi0Nf6jZBbwMegcNr/nyBZHdm\n"
    "1h9qyWSi/sJ7j7WBMffxgfTOFvb1ykWPMPFy3h99D5Ku7H/wzZHKxwyHAAjS5raa\n"
    "v3l5vVefmJpbWZckMWkT4l8cxYPFOoAyudcr+X4mMZe2CTQW0qjzS301zIK6rapL\n"
    "yCS5vyevAgMBAAECggEAF+CL0V6jfDhtw+5ey9KiXClW1k4xPApadIhZPpJEEy4v\n"
    "ha8UfGsomDIWr5wtC/APplam4IS0VN289SmNosqLOdgUainhUKDZCbjWtTmkmrNC\n"
    "4uewEczg3X7Oe1AZpuGT+r4V1lg7YtELFPXHWv7thDg+w01aTDY4wGTa9/mvf+G+\n"
    "6lLNdKHLiRSOLCIbTvgkQG866LDOG59n0nN86s5+czVEswxa0oDEmvCPSJrfARMv\n"
    "68iJNIhOXDe8LFkpiZFMW680nRABXLsml0r1ZWm6OiXEK4+AJleD4gQuxwmFyLsu\n"
    "7IjZ0ZO+MgjV7vL6KH9ArHIYW3Q5n7yUHpkr9Mns0QKBgQD6s9T989cjqHTsb+xE\n"
    "wT15WdG92Cg0Ypq/fCQZJZl0+IrACElr8nMWBSa66KbTQHI30MmnoxA5vjZNUNNq\n"
    "BDueXzUwO8iNcWEx06U4WgCJfPJ0Rue1jNqp+9aTQTQTVGc+PR3X7AYBC+h9PPR4\n"
    "NfORfsoTMhBHlT0qOm4oM6bZswKBgQDJkZLKgQ0ZXnCMWZUHk4BLYWnATNKNjwMh\n"
    "4vegUku7gs5ZB30KGxWLJlbONtVyDcHFe6YvcokP8l1Af9VsjebzBcCRjvK5/BUY\n"
    "XY+bjglqp4aIubYSkxC/sLoRjORSCKMhVKqrGeF0bwh0BMCmPMEV6i3bKdgZAK7f\nxMvQMnWEFQKBgFOVhVut4nqW/XSe1C0QKEi/M3iSCsV8Yo+Y+ggQSxt+ifQAT0pY\n"
    "KRqcWQ9T5drkz6/gQntLmGtICZ65ZeMgyifBImCUbgcKWBdesuUYzLkKGWO/CB21\n"
    "emnV9vJdeNlA+LL9eWe130KWD8tBeVhi1HQby4+ez2KuVRgxJuzsW6KVAoGBAKTu\n"
    "ebc7W3WLofolft0hI1QK1FYmRg7Qm1aJ+eb0D8XRpXiRuQ2g1cLzTwoTMhnOCeTG\n"
    "ZVfjlyU2Qnl5YDAf+H6YEVbJKfFmw/gY7l3xHeFoTJvpoYKXVZgUSlv79gLt0FWA\n"
    "itnQJnt4MumDzgL4KWH+KSFwnsLunSi6Ra8I6sF1AoGBAPW5gXC0iq+YOnsIREWG\n"
    "kidkadBUbRx0wEfi0CgzBLS6HX7oSwQ3hoJUIIZd8dm87EcBea5tkR8VGtzC6x+Y\n"
    "xJ0zxBVpicv8MG7l2KwynXmY3G/i3VisMS4riBP7EvHAK1MRdUTFmQpnQHPF/mPv\n"
    "Bg+x8PJDCoHgeVCxu5JQ+dMb\n"
    "-----END PRIVATE KEY-----\n"
)


def make_test_token(
    sub: str = "authed-fixture-sub",
    email: str = "authed-fixture@example.com",
    username: str = "authedfixtureuser",
    expires_in: int = 3600,
    kid: str = "test-key-id",
    aud: str | None = None,
    iss: str | None = None,
    private_pem: str | None = None,
    roles: list[str] | None = None,
) -> str:
    claims = {
        "sub": sub,
        "email": email,
        "preferred_username": username,
        "iss": iss or settings.keycloak_issuer,
        "aud": aud or settings.keycloak_client_id,
        "exp": time.time() + expires_in,
    }
    if roles is not None:
        claims["roles"] = roles
    return jwt.encode(
        claims,
        private_pem or _TEST_PRIVATE_PEM,
        algorithm="RS256",
        headers={"kid": kid},
    )


@pytest.fixture(autouse=True)
def mock_jwks(monkeypatch):
    monkeypatch.setattr("app.core.security._jwks", lambda: TEST_JWKS)


@pytest.fixture(scope="session")
def event_loop() -> Generator[asyncio.AbstractEventLoop, None, None]:
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture
async def conn() -> AsyncGenerator:
    from app.db.pool import SEARCH_PATH, create_pool
    DSN = f"postgresql://alpha:alpha_password@localhost:5432/{os.environ.get('OLTP_TEST_DB', 'research_test')}"
    pool = await create_pool(DSN, SEARCH_PATH)
    async with pool.acquire() as c:
        tx = c.transaction()
        await tx.start()
        try:
            yield c
        finally:
            await tx.rollback()
    await pool.close()


@pytest_asyncio.fixture
async def client(conn) -> AsyncGenerator[AsyncClient, None]:
    async def override_get_conn():
        yield conn

    app.dependency_overrides[get_conn] = override_get_conn

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def authed_client(client: AsyncClient, conn) -> AsyncGenerator[AsyncClient, None]:
    from app.db.users import upsert_user_from_claims

    claims = {
        "sub": "authed-fixture-sub",
        "email": "authed-fixture@example.com",
        "preferred_username": "authedfixtureuser",
        "email_verified": True,
    }
    await upsert_user_from_claims(conn, claims)
    token = make_test_token(
        sub=claims["sub"],
        email=claims["email"],
        username=claims["preferred_username"],
    )
    client.headers["Authorization"] = f"Bearer {token}"

    yield client


@pytest_asyncio.fixture
async def seeded_ranked_alpha(conn):
    import datetime as dt

    from app.db import alpha as alpha_repo
    from app.db import runs as runs_repo
    from app.db import users as users_repo

    u = await users_repo.create_user(
        conn, email="rank@e.com", username="rank_user"
    )
    a, _ = await alpha_repo.create_or_get_alpha(
        conn, user_id=u.id, name="rank-alpha", description=None, tags=[],
        expression="close", settings={},
    )
    await conn.execute(
        "INSERT INTO pool.member (alpha_id, admitted_on, frozen_at, left_on) VALUES ($1, CURRENT_DATE, now(), NULL) ON CONFLICT (alpha_id) DO UPDATE SET left_on = NULL",
        a.id,
    )
    run = await runs_repo.create_run(
        conn, alpha_id=a.id, universe="STUB5",
        backtest_start_date=dt.date(2021, 1, 1), backtest_end_date=dt.date(2021, 12, 31),
        settings={}, trigger_type="os_validation",
    )
    await conn.execute("UPDATE research.alpha_runs SET status='success' WHERE id=$1", run.id)
    return a.id, a.id


@pytest_asyncio.fixture
async def staff_client(client: AsyncClient, conn):
    from app.db import web_staff as staff_repo
    from app.db.users import upsert_user_from_claims
    from app.db.web_staff import Role

    created_clients: list[AsyncClient] = []

    async def _make(username: str, role: Role | None = None) -> tuple[AsyncClient, int]:
        claims = {
            "sub": username,
            "email": f"{username}@example.com",
            "preferred_username": username,
            "email_verified": True,
        }
        user = await upsert_user_from_claims(conn, claims)
        if role is not None:
            await staff_repo.grant(conn, user_id=user.id, role=role, granted_by=None)

        token = make_test_token(
            sub=claims["sub"],
            email=claims["email"],
            username=claims["preferred_username"],
        )

        async def override_get_conn():
            yield conn

        app.dependency_overrides[get_conn] = override_get_conn

        ac = AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": f"Bearer {token}"},
        )
        created_clients.append(ac)
        return ac, user.id

    try:
        yield _make
    finally:
        for ac in created_clients:
            await ac.aclose()

