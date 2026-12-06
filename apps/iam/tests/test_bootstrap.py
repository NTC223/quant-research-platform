from iam import store
from iam.bootstrap import bootstrap, main


async def test_bootstrap_idempotent(conn, kc):
    pw = await bootstrap(kc, conn, "root", "root@x.org")
    assert pw
    (uid,) = kc.users
    assert kc.users[uid]["username"] == "root" and kc.users[uid]["email"] == "root@x.org"

    assert await bootstrap(kc, conn, "root", "root@x.org") is None
    assert len(kc.users) == 1
    assert await store.all_attachments(conn) == [("AdministratorAccess", "user", uid)]
    assert [r["action"] for r in await store.list_audit(conn)] == ["Bootstrap", "Bootstrap"]


async def test_bootstrap_existing_user_gets_admin(conn, kc):
    uid = kc.add_user("root")
    assert await bootstrap(kc, conn, "Root", "root@x.org") is None
    assert await store.all_attachments(conn) == [("AdministratorAccess", "user", uid)]


async def test_cli_prints_password_once(conn, kc, capsys):
    async def connect():
        return conn

    await main(["--username", "root", "--email", "root@x.org"], kc=kc, connect=connect)
    assert capsys.readouterr().out.strip() == f"temporary_password: tmp-{next(iter(kc.users))}"
    await main(["--username", "root", "--email", "root@x.org"], kc=kc, connect=connect)
    assert capsys.readouterr().out.strip() == "user đã có — giữ mật khẩu cũ"
