import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

import asyncpg

from iam.catalog import BUILTIN_POLICIES
from iam.policy import validate_document

_BUILTIN_DESCRIPTIONS = {
    "AdministratorAccess": "Full access to every action (locked, cannot be edited or deleted)",
    "DataEngineerAccess": "Access to data services: Airflow, Flower, Spark, Trino, MinIO, Grafana",
    "DataAnalystAccess": "Access to Superset (BI on the lakehouse)",
}

_DDL = """
CREATE SCHEMA IF NOT EXISTS iam;

CREATE TABLE IF NOT EXISTS iam.policies (
    id          bigserial PRIMARY KEY,
    name        text NOT NULL UNIQUE,
    description text NOT NULL DEFAULT '',
    document    jsonb NOT NULL,
    locked      boolean NOT NULL DEFAULT false,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS iam.policy_attachments (
    policy_id      bigint NOT NULL REFERENCES iam.policies(id) ON DELETE RESTRICT,
    principal_type text NOT NULL CHECK (principal_type IN ('user', 'group')),
    principal_id   text NOT NULL,
    PRIMARY KEY (policy_id, principal_type, principal_id)
);

CREATE INDEX IF NOT EXISTS policy_attachments_principal_idx
    ON iam.policy_attachments (principal_type, principal_id);

CREATE TABLE IF NOT EXISTS iam.audit_log (
    id             bigserial PRIMARY KEY,
    at             timestamptz NOT NULL DEFAULT now(),
    actor_sub      text NOT NULL,
    actor_username text NOT NULL,
    action         text NOT NULL,
    target         text NOT NULL,
    before         jsonb,
    after          jsonb
);

CREATE INDEX IF NOT EXISTS audit_log_target_idx ON iam.audit_log (target);
"""


class PolicyLocked(Exception):
    pass


class PolicyInUse(Exception):
    pass


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


@dataclass
class Policy:
    name: str
    description: str
    document: dict
    locked: bool
    created_at: datetime
    updated_at: datetime


def _load(value):
    if value is None or not isinstance(value, str):
        return value
    return json.loads(value)


def _policy(row) -> Policy:
    return Policy(
        name=row["name"],
        description=row["description"],
        document=_load(row["document"]),
        locked=row["locked"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


_COLS = "name, description, document, locked, created_at, updated_at"


async def migrate(conn: asyncpg.Connection) -> None:
    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext('iam.migrate'))")
        await conn.execute(_DDL)
        for name, (document, locked) in BUILTIN_POLICIES.items():
            await conn.execute(
                "INSERT INTO iam.policies (name, description, document, locked) "
                "VALUES ($1, $2, $3::jsonb, $4) ON CONFLICT (name) DO NOTHING",
                name,
                _BUILTIN_DESCRIPTIONS.get(name, ""),
                json.dumps(document),
                locked,
            )


async def list_policies(conn: asyncpg.Connection) -> list[Policy]:
    rows = await conn.fetch(f"SELECT {_COLS} FROM iam.policies ORDER BY name")
    return [_policy(r) for r in rows]


async def get_policy(conn: asyncpg.Connection, name: str) -> Policy:
    row = await conn.fetchrow(f"SELECT {_COLS} FROM iam.policies WHERE name = $1", name)
    if row is None:
        raise NotFound(name)
    return _policy(row)


async def create_policy(conn: asyncpg.Connection, name: str, description: str, document: dict) -> Policy:
    validate_document(document)
    try:
        row = await conn.fetchrow(
            f"INSERT INTO iam.policies (name, description, document) VALUES ($1, $2, $3::jsonb) RETURNING {_COLS}",
            name,
            description,
            json.dumps(document),
        )
    except asyncpg.UniqueViolationError as e:
        raise Conflict(name) from e
    return _policy(row)


async def update_policy(conn: asyncpg.Connection, name: str, description: str, document: dict) -> Policy:
    validate_document(document)
    current = await get_policy(conn, name)
    if current.locked:
        raise PolicyLocked(name)
    row = await conn.fetchrow(
        "UPDATE iam.policies SET description = $2, document = $3::jsonb, updated_at = now() "
        f"WHERE name = $1 RETURNING {_COLS}",
        name,
        description,
        json.dumps(document),
    )
    return _policy(row)


async def delete_policy(conn: asyncpg.Connection, name: str) -> None:
    current = await get_policy(conn, name)
    if current.locked:
        raise PolicyLocked(name)
    try:
        await conn.execute("DELETE FROM iam.policies WHERE name = $1", name)
    except asyncpg.ForeignKeyViolationError as e:
        raise PolicyInUse(name) from e


async def attach(conn: asyncpg.Connection, policy: str, ptype: str, pid: str) -> None:
    result = await conn.execute(
        "INSERT INTO iam.policy_attachments (policy_id, principal_type, principal_id) "
        "SELECT id, $2, $3 FROM iam.policies WHERE name = $1 ON CONFLICT DO NOTHING",
        policy,
        ptype,
        pid,
    )
    if result == "INSERT 0 0":
        await get_policy(conn, policy)


async def detach(conn: asyncpg.Connection, policy: str, ptype: str, pid: str) -> None:
    await conn.execute(
        "DELETE FROM iam.policy_attachments WHERE principal_type = $2 AND principal_id = $3 "
        "AND policy_id = (SELECT id FROM iam.policies WHERE name = $1)",
        policy,
        ptype,
        pid,
    )


async def attachments_of_policy(conn: asyncpg.Connection, name: str) -> list[tuple[str, str]]:
    rows = await conn.fetch(
        "SELECT a.principal_type, a.principal_id FROM iam.policy_attachments a "
        "JOIN iam.policies p ON p.id = a.policy_id WHERE p.name = $1 "
        "ORDER BY a.principal_type, a.principal_id",
        name,
    )
    return [(r["principal_type"], r["principal_id"]) for r in rows]


async def all_attachments(conn: asyncpg.Connection) -> list[tuple[str, str, str]]:
    rows = await conn.fetch(
        "SELECT p.name, a.principal_type, a.principal_id FROM iam.policy_attachments a "
        "JOIN iam.policies p ON p.id = a.policy_id ORDER BY p.name, a.principal_type, a.principal_id"
    )
    return [(r["name"], r["principal_type"], r["principal_id"]) for r in rows]


async def delete_principal(conn: asyncpg.Connection, ptype: str, pid: str) -> int:
    result = await conn.execute(
        "DELETE FROM iam.policy_attachments WHERE principal_type = $1 AND principal_id = $2", ptype, pid
    )
    return int(result.split()[-1])


async def policies_for(conn: asyncpg.Connection, sub: str, groups: Sequence[str]) -> list[tuple[str, dict]]:
    rows = await conn.fetch(
        "SELECT DISTINCT p.name, p.document FROM iam.policies p "
        "JOIN iam.policy_attachments a ON a.policy_id = p.id "
        "WHERE (a.principal_type = 'user' AND a.principal_id = $1) "
        "   OR (a.principal_type = 'group' AND a.principal_id = ANY($2::text[])) "
        "ORDER BY p.name",
        sub,
        list(groups),
    )
    return [(r["name"], _load(r["document"])) for r in rows]


async def audit(
    conn: asyncpg.Connection,
    actor_sub: str,
    actor_username: str,
    action: str,
    target: str,
    before: dict | None,
    after: dict | None,
) -> None:
    await conn.execute(
        "INSERT INTO iam.audit_log (actor_sub, actor_username, action, target, before, after) "
        "VALUES ($1, $2, $3, $4, $5::jsonb, $6::jsonb)",
        actor_sub,
        actor_username,
        action,
        target,
        None if before is None else json.dumps(before),
        None if after is None else json.dumps(after),
    )


async def list_audit(conn: asyncpg.Connection, limit: int = 100, target: str | None = None) -> list[dict]:
    rows = await conn.fetch(
        "SELECT id, at, actor_sub, actor_username, action, target, before, after FROM iam.audit_log "
        "WHERE ($2::text IS NULL OR target = $2) ORDER BY id DESC LIMIT $1",
        limit,
        target,
    )
    out = []
    for r in rows:
        d = dict(r)
        d["before"] = _load(d["before"])
        d["after"] = _load(d["after"])
        out.append(d)
    return out
