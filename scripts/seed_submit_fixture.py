import asyncio
import json
import os
import random
import sys

import asyncpg


async def main() -> int:
    dsn = os.environ.get("SEED_DSN") or (
        f"postgresql://{os.environ.get('POSTGRES_USER', 'alpha')}:{os.environ.get('POSTGRES_PASSWORD', 'alpha_password')}"
        f"@localhost:5432/{os.environ.get('POSTGRES_DB', 'alpha_app')}"
    )
    conn = await asyncpg.connect(dsn, server_settings={"search_path": "research,pool,auth,community,public"})
    try:
        user_id = await conn.fetchval(
            "select id from auth.users where username = $1", "testuser")
        if user_id is None:
            print("KHÔNG có user 'testuser' -- chạy scripts/k1_live_acceptance.sh trước")
            return 1

        while True:
            hau_to = random.randint(10000, 99999)
            name = f"f4-seed-{hau_to}"
            exists = await conn.fetchval(
                "select 1 from research.alpha where user_id = $1 and name = $2",
                user_id, name
            )
            if not exists:
                break

        from app.services.alpha_identity import complete_settings
        settings_json = json.dumps(complete_settings({}))

        aid = await conn.fetchval(
            "insert into research.alpha (user_id, name, expression, compiled_artifact, settings) "
            "values ($1, $2, 'close', $3::jsonb, $4::jsonb) returning id",
            user_id, name, json.dumps({"artifact": {"dsl_version": "0.1.0"}}), settings_json)
        rid = await conn.fetchval(
            "insert into research.alpha_runs (alpha_id, trigger_type, status) "
            "values ($1, 'manual', 'success') returning id",
            aid)
        await conn.execute(
            "insert into research.run_result (run_id, is_gate) values ($1, $2::jsonb)",
            rid, json.dumps([{"name": "Sharpe", "status": "PASS"}]),
        )
        await conn.execute(
            "insert into research.self_correlation_check (run_id, request_id, checked_at, passed) "
            "values ($1, gen_random_uuid(), now(), true)",
            rid,
        )

        print(f"alpha_id={aid} run_id={rid}")
        return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
