import json
from pathlib import Path

import pytest
import app.db
import app.services

_worker_app = Path(__file__).resolve().parents[2] / "apps" / "worker" / "app"
for _pkg, _sub in ((app.db, "db"), (app.services, "services")):
    _p = str(_worker_app / _sub)
    if _p not in _pkg.__path__:
        _pkg.__path__.append(_p)

from app.services.submission import _load_artifact


async def _seed_alpha(conn, artifact_wrapper: dict) -> int:
    uid = await conn.fetchval(
        "insert into users (username, email, keycloak_id) "
        "values ('la_u', 'la@x.io', 'x') returning id")
    return await conn.fetchval(
        "insert into research.alpha (user_id, name, expression, compiled_artifact, settings) "
        "values ($1, 'la_a', 'close', $2::jsonb, '{}'::jsonb) returning id",
        uid, json.dumps(artifact_wrapper))


@pytest.mark.asyncio
async def test_unwraps_the_compile_and_wrap_envelope(conn):
    wrapped = {
        "artifact": {"dsl_version": "0.1.0", "operator_registry_version": "0.4.0",
                     "dag": {"outputs": {"alpha": "n1"}, "nodes": {}},
                     "dependencies": {"fields": ["close"], "lookback_days": 0}},
        "is_valid": True,
        "diagnostics": [],
        "fingerprint": {"dsl_version": "0.1.0"},
        "compiled_at": "2026-09-03T00:00:00+00:00",
    }
    aid = await _seed_alpha(conn, wrapped)
    artifact = await _load_artifact(conn, aid)
    assert artifact == wrapped["artifact"]
    assert artifact["dsl_version"] == "0.1.0"
    assert artifact["operator_registry_version"] == "0.4.0"


@pytest.mark.asyncio
async def test_raises_when_wrapper_has_no_artifact_key(conn):
    aid = await _seed_alpha(conn, {"is_valid": False, "diagnostics": ["bad"]})
    with pytest.raises(ValueError, match="artifact"):
        await _load_artifact(conn, aid)


@pytest.mark.asyncio
async def test_raises_when_version_has_no_parameters(conn):
    uid = await conn.fetchval(
        "insert into users (username, email, keycloak_id) "
        "values ('la_u2', 'la2@x.io', 'x') returning id")
    aid = await conn.fetchval(
        "insert into research.alpha (user_id, name, expression, compiled_artifact, settings) "
        "values ($1, 'la_a2', 'close2', '{}'::jsonb, '{}'::jsonb) returning id", uid)
    with pytest.raises(ValueError, match="compiled_artifact"):
        await _load_artifact(conn, aid)
