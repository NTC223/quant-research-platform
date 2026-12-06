from __future__ import annotations

import asyncio
import sys
import time

import asyncpg
import httpx

API_BASE = "http://localhost:8000/api/v1"
DB_DSN = "postgresql://alpha:alpha_password@localhost:5432/alpha_app"

START_DATE = "2015-01-01"
END_DATE = "2025-01-01"

FORMULAS = {
    "pool_a": "rank(ts_mean(close, 20))",
    "pool_b": "ts_mean(close, 20) - ts_mean(close, 5)",
    "pool_c": "0 - rank(ts_mean(close, 20))",
}

TEARDOWN_ORDER = ("alpha_submission", "run_result", "self_correlation_check", "alpha_runs", "alpha_tag", "alpha")

POLL_TIMEOUT_S = 300
POLL_INTERVAL_S = 3


async def _register_and_login(client: httpx.AsyncClient, username: str) -> dict:
    reg = await client.post(
        "/auth/register",
        json={
            "email": f"{username}@example.com",
            "username": username,
            "password": "PoolFixture1234",
            "full_name": "Pool Fixture",
        },
    )
    if reg.status_code not in (201, 400, 409):
        reg.raise_for_status()
    resp = await client.post(
        "/auth/login",
        data={"username": username, "password": "PoolFixture1234"},
    )
    resp.raise_for_status()
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


async def _create_alpha(client: httpx.AsyncClient, headers: dict, alpha_id: str, formula: str) -> int:
    resp = await client.post(
        "/alphas/",
        headers=headers,
        json={
            "name": f"pool-fixture-{alpha_id}",
            "description": "B2a pool runtime fixture",
            "code": {"type": "expression", "value": formula},
            "raw_code": formula,
        },
    )
    resp.raise_for_status()
    return resp.json()["id"]


async def _poll(client: httpx.AsyncClient, headers: dict, url: str, field: str, done_values: set[str]) -> dict:
    deadline = time.monotonic() + POLL_TIMEOUT_S
    body = None
    while time.monotonic() < deadline:
        resp = await client.get(url, headers=headers)
        if resp.status_code != 404:
            resp.raise_for_status()
            body = resp.json()
            if body.get(field) in done_values:
                return body
        await asyncio.sleep(POLL_INTERVAL_S)
    raise TimeoutError(f"Hết {POLL_TIMEOUT_S}s chờ {url} có {field} trong {done_values}, cuối cùng: {body}")


async def _promote_one(client: httpx.AsyncClient, headers: dict, alpha_id: int) -> int:
    resp = None
    for attempt in range(5):
        resp = await client.post(
            "/simulations/",
            headers=headers,
            json={
                "alpha_id": alpha_id,
                "universe": "STUB5",
                "settings": {"universe": "STUB5"},
                "start_date": START_DATE,
                "end_date": END_DATE,
            },
        )
        if resp.status_code == 201:
            break
        if resp.status_code == 404 and attempt < 4:
            await asyncio.sleep(0.5 * (attempt + 1))
            continue
        raise RuntimeError(f"alpha {alpha_id}: POST /simulations/ -> {resp.status_code}: {resp.text}")
    sim_id = resp.json()["id"]

    sim = await _poll(
        client, headers, f"/simulations/{sim_id}", "status", {"completed", "failed", "cancelled"}
    )
    if sim["status"] != "completed":
        raise RuntimeError(f"alpha {alpha_id}: simulate {sim['status']}: {sim.get('error_message')}")

    submission = await _poll(
        client, headers, f"/alphas/{alpha_id}/submission", "status", {"simulated", "rejected"}
    )
    if submission["status"] != "simulated":
        raise RuntimeError(
            f"alpha {alpha_id}: không đạt cổng IS, status={submission['status']}, "
            f"validation_result={submission.get('validation_result')}"
        )

    resp = await client.post(f"/alphas/{alpha_id}/submit", headers=headers)
    if resp.status_code != 202:
        raise RuntimeError(f"alpha {alpha_id}: submit trả {resp.status_code}: {resp.text}")
    res_data = resp.json()
    promoted_id = res_data.get("alpha_id")

    final = await _poll(
        client, headers, f"/alphas/{alpha_id}/submission", "status", {"live", "rejected"}
    )
    if final["status"] != "live":
        raise RuntimeError(
            f"alpha {alpha_id}: OS validation rejected: {final.get('validation_result')}. "
            "Nếu tiêu chí trượt là os_sharpe_floor, hạ tiếp giá trị trong "
            "configs/universes/registry.yaml (STUB5) và ghi lại con số đã dùng. "
            "KHÔNG sửa code cổng."
        )
    return promoted_id


async def seed() -> None:
    async with httpx.AsyncClient(base_url=API_BASE, timeout=30.0) as client:
        headers = await _register_and_login(client, "pool_fixture_user")
        promoted_ids: dict[str, int] = {}
        for alpha_id, formula in FORMULAS.items():
            created_id = await _create_alpha(client, headers, alpha_id, formula)
            promoted_id = await _promote_one(client, headers, created_id)
            promoted_ids[alpha_id] = promoted_id
            print(f"{alpha_id}: alpha_id={promoted_id} status=live")
    for alpha_id, vid in promoted_ids.items():
        print(f"{alpha_id} -> alpha_id={vid}")


_FIXTURE_NAME_PATTERN = "pool-fixture-%"

_ALPHA_ID_SUBQUERY = (
    "SELECT a.id FROM research.alpha a "
    f"WHERE a.name LIKE '{_FIXTURE_NAME_PATTERN}'"
)


async def teardown() -> None:
    conn = await asyncpg.connect(DB_DSN, server_settings={"search_path": "research,pool,auth,community,public"})
    try:
        async with conn.transaction():
            for table in TEARDOWN_ORDER:
                if table == "alpha":
                    await conn.execute(f"DELETE FROM research.alpha WHERE name LIKE '{_FIXTURE_NAME_PATTERN}'")
                elif table == "alpha_tag":
                    await conn.execute(
                        f"DELETE FROM research.{table} WHERE alpha_id IN ({_ALPHA_ID_SUBQUERY})"
                    )
                elif table in ("run_result", "self_correlation_check"):
                    await conn.execute(
                        f"DELETE FROM research.{table} WHERE run_id IN "
                        f"(SELECT id FROM research.alpha_runs WHERE alpha_id IN ({_ALPHA_ID_SUBQUERY}))"
                    )
                else:
                    await conn.execute(
                        f"DELETE FROM {table} WHERE alpha_id IN ({_ALPHA_ID_SUBQUERY})"
                    )
        print("teardown: OK")
    finally:
        await conn.close()


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] not in ("seed", "teardown"):
        print("Usage: pool_fixture.py seed|teardown", file=sys.stderr)
        sys.exit(2)
    asyncio.run(seed() if sys.argv[1] == "seed" else teardown())


if __name__ == "__main__":
    main()
