import datetime as dt
import uuid
import pytest
from pathlib import Path
import app.db

_worker_db = Path(__file__).resolve().parents[2] / "apps" / "worker" / "app" / "db"
if str(_worker_db) not in app.db.__path__:
    app.db.__path__.append(str(_worker_db))

from app.db.writer import upsert_os_run


async def _version(conn) -> int:
    uid = await conn.fetchval("insert into users (username, email, keycloak_id) "
                              "values ('os_u', 'os@x.io','x') returning id")
    return await conn.fetchval("insert into research.alpha (user_id, name, expression, settings) "
                               "values ($1, 'os_a', 'close', '{}') returning id", uid)


@pytest.mark.asyncio
async def test_retry_with_the_same_job_id_converges_to_one_row(conn):
    aid = await _version(conn)
    jid = str(uuid.uuid4())
    kw = dict(alpha_id=aid, job_id=jid, universe="STUB5", settings={},
              start=dt.date(2023, 1, 1), end=dt.date(2025, 1, 1))
    first = await upsert_os_run(conn, **kw)
    second = await upsert_os_run(conn, **kw)
    assert first == second
    assert await conn.fetchval(
        "select count(*) from alpha_runs where alpha_id=$1 and trigger_type='os_validation'", aid) == 1


@pytest.mark.asyncio
async def test_writes_trigger_type_os_validation(conn):
    aid = await _version(conn)
    rid = await upsert_os_run(conn, alpha_id=aid, job_id=str(uuid.uuid4()), universe="STUB5",
                              settings={}, start=dt.date(2023, 1, 1), end=dt.date(2025, 1, 1))
    assert await conn.fetchval("select trigger_type from alpha_runs where id=$1", rid) == "os_validation"
