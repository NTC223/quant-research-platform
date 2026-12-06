import pytest

from iam import store
from iam.policy import PolicyError

DOC = {"Version": "2026-10-09", "Statement": [{"Effect": "Allow", "Action": "trino:Access", "Resource": "*"}]}
DOC2 = {"Version": "2026-10-09", "Statement": [{"Effect": "Allow", "Action": "spark:Access", "Resource": "*"}]}


async def test_migrate_idempotent_seeds_builtins(conn):
    await store.migrate(conn)
    await store.migrate(conn)
    pols = await store.list_policies(conn)
    assert sorted(p.name for p in pols) == ["AdministratorAccess", "DataAnalystAccess", "DataEngineerAccess"]
    by = {p.name: p for p in pols}
    assert by["AdministratorAccess"].locked is True
    assert by["DataEngineerAccess"].locked is False
    assert by["DataAnalystAccess"].locked is False


async def test_locked_policy_cannot_change(conn):
    with pytest.raises(store.PolicyLocked):
        await store.update_policy(conn, "AdministratorAccess", "x", DOC)
    with pytest.raises(store.PolicyLocked):
        await store.delete_policy(conn, "AdministratorAccess")


async def test_delete_attached_policy_rejected(conn):
    await store.create_policy(conn, "A", "a", DOC)
    await store.attach(conn, "A", "user", "u1")
    with pytest.raises(store.PolicyInUse):
        await store.delete_policy(conn, "A")
    await store.detach(conn, "A", "user", "u1")
    await store.delete_policy(conn, "A")
    with pytest.raises(store.NotFound):
        await store.get_policy(conn, "A")


async def test_policies_for_union_user_and_groups(conn):
    await store.create_policy(conn, "A", "a", DOC)
    await store.create_policy(conn, "B", "b", DOC2)
    await store.attach(conn, "A", "user", "u1")
    await store.attach(conn, "B", "group", "de")
    got = await store.policies_for(conn, "u1", ["de", "x"])
    assert {n for n, _ in got} == {"A", "B"}
    assert all(isinstance(d, dict) for _, d in got)
    got = await store.policies_for(conn, "u1", ["x"])
    assert {n for n, _ in got} == {"A"}


async def test_attach_idempotent_and_delete_principal(conn):
    await store.create_policy(conn, "B", "b", DOC2)
    await store.attach(conn, "B", "group", "de")
    await store.attach(conn, "B", "group", "de")
    assert await store.attachments_of_policy(conn, "B") == [("group", "de")]
    assert await store.all_attachments(conn) == [("B", "group", "de")]
    assert await store.delete_principal(conn, "group", "de") == 1
    assert await store.attachments_of_policy(conn, "B") == []
    with pytest.raises(store.NotFound):
        await store.attach(conn, "nope", "user", "u1")


async def test_create_invalid_document_rejected(conn):
    before = len(await store.list_policies(conn))
    with pytest.raises(PolicyError):
        await store.create_policy(conn, "Bad", "bad", {"Version": "x"})
    assert len(await store.list_policies(conn)) == before
    with pytest.raises(store.Conflict):
        await store.create_policy(conn, "DataEngineerAccess", "dup", DOC)


async def test_update_policy_changes_and_touches_updated_at(conn):
    p = await store.create_policy(conn, "A", "a", DOC)
    q = await store.update_policy(conn, "A", "a2", DOC2)
    assert q.description == "a2" and q.document == DOC2
    assert q.updated_at >= p.updated_at


async def test_audit_newest_first_and_filter(conn):
    await store.audit(conn, "s1", "alice", "CreatePolicy", "policy/A", None, {"k": 1})
    await store.audit(conn, "s1", "alice", "AttachPolicy", "user/u1", {"a": 1}, {"a": 2})
    rows = await store.list_audit(conn)
    assert [r["action"] for r in rows] == ["AttachPolicy", "CreatePolicy"]
    assert set(rows[0]) == {"id", "at", "actor_sub", "actor_username", "action", "target", "before", "after"}
    assert rows[0]["before"] == {"a": 1} and rows[1]["before"] is None
    only = await store.list_audit(conn, target="policy/A")
    assert [r["action"] for r in only] == ["CreatePolicy"]
    assert len(await store.list_audit(conn, limit=1)) == 1


@pytest.mark.parametrize(
    "dsn",
    [
        "postgresql://u:p@db:5432/alpha_app",
        "postgresql://u:p@db/alpha_app?sslmode=disable",
        "postgresql://u:p@db/postgres?dbname=alpha_app",
    ],
)
def test_conftest_refuses_alpha_app(dsn):
    from tests.conftest import check_test_dsn

    with pytest.raises(pytest.exit.Exception):
        check_test_dsn(dsn)


def test_conftest_accepts_scratch_db():
    from tests.conftest import check_test_dsn

    check_test_dsn("postgresql://postgres:iam@localhost:55432/postgres")
