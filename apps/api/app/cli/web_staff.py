from __future__ import annotations

import sys

from app.db import users as users_repo
from app.db import web_staff as staff_repo
from app.db import web_staff_audit as audit_repo


async def run(conn, argv: list[str]) -> int:
    if not argv:
        print(
            "Usage: python -m app.cli.web_staff [grant-lead <username> | revoke-lead <username> | list]",
            file=sys.stderr,
        )
        return 2

    cmd = argv[0]

    if cmd == "grant-lead":
        if len(argv) < 2:
            print("Error: missing username for grant-lead", file=sys.stderr)
            return 2
        username = argv[1].strip()
        user = await users_repo.get_user_by_username(conn, username)
        if user is None:
            print(f"Error: user '{username}' not found in auth.users", file=sys.stderr)
            return 1

        existing = await staff_repo.get_staff(conn, user.id)
        before_state = (
            {"role": existing.role}
            if existing is not None and existing.revoked_at is None
            else None
        )

        try:
            await staff_repo.grant(conn, user_id=user.id, role="lead", granted_by=None)
        except ValueError as exc:
            if "already active" in str(exc):
                print(f"Error: user '{username}' is already an active lead", file=sys.stderr)
                return 1
            raise

        await audit_repo.record(
            conn,
            actor_user_id=None,
            actor_kind="cli",
            action="staff.grant",
            target_type="user",
            target_id=user.id,
            before=before_state,
            after={"role": "lead"},
            reason=None,
        )
        print(f"Granted lead role to user '{username}' (id={user.id}).")
        return 0

    elif cmd == "revoke-lead":
        if len(argv) < 2:
            print("Error: missing username for revoke-lead", file=sys.stderr)
            return 2
        username = argv[1].strip()
        user = await users_repo.get_user_by_username(conn, username)
        if user is None:
            print(f"Error: user '{username}' not found in auth.users", file=sys.stderr)
            return 1

        existing = await staff_repo.get_staff(conn, user.id)
        if existing is None or existing.revoked_at is not None:
            print(f"Error: user '{username}' is not active staff", file=sys.stderr)
            return 1

        if existing.role != "lead":
            print(f"Error: user '{username}' is not a lead (role='{existing.role}')", file=sys.stderr)
            return 1

        before_state = {"role": existing.role}
        revoked = await staff_repo.revoke(conn, user_id=user.id, revoked_by=None)
        if revoked is None:
            print(f"Error: failed to revoke staff role for '{username}'", file=sys.stderr)
            return 1

        await audit_repo.record(
            conn,
            actor_user_id=None,
            actor_kind="cli",
            action="staff.revoke",
            target_type="user",
            target_id=user.id,
            before=before_state,
            after={"role": None},
            reason=None,
        )
        print(f"Revoked staff role for user '{username}' (id={user.id}).")
        return 0

    elif cmd == "list":
        staff_members = await staff_repo.list_staff(conn)
        if not staff_members:
            print("No staff members found.")
            return 0

        header = f"{'USER ID':<8} {'USERNAME':<20} {'ROLE':<10} {'STATUS':<10} {'GRANTED AT':<25} {'GRANTED BY':<15}"
        print(header)
        print("-" * len(header))
        for s in staff_members:
            status = "active" if s.revoked_at is None else "revoked"
            granted_by = s.granted_by_username or "cli"
            granted_at_str = s.granted_at.strftime("%Y-%m-%d %H:%M:%S") if s.granted_at else ""
            print(
                f"{s.user_id:<8} {s.username:<20} {s.role:<10} {status:<10} {granted_at_str:<25} {granted_by:<15}"
            )
        return 0

    else:
        print(f"Error: unknown command '{cmd}'", file=sys.stderr)
        return 2


def main() -> None:
    import asyncio
    from app.core.config import get_settings
    from app.db.pool import SEARCH_PATH, create_pool

    settings = get_settings()

    async def _amain() -> int:
        pool = await create_pool(settings.database_url, SEARCH_PATH)
        try:
            async with pool.acquire() as conn:
                tx = conn.transaction()
                await tx.start()
                try:
                    code = await run(conn, sys.argv[1:])
                    if code == 0:
                        await tx.commit()
                    else:
                        await tx.rollback()
                    return code
                except Exception:
                    await tx.rollback()
                    raise
        finally:
            await pool.close()

    exit_code = asyncio.run(_amain())
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
