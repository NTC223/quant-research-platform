from __future__ import annotations

import datetime as dt
import uuid
import pytest


async def _make_user(conn, username: str = "u_state") -> int:
    return await conn.fetchval(
        "INSERT INTO auth.users (username, email, keycloak_id) VALUES ($1, $1 || '@test.io', $1) RETURNING id",
        username,
    )


async def _make_alpha(conn, user_id: int, name: str) -> int:
    return await conn.fetchval(
        "INSERT INTO research.alpha (user_id, name, expression, settings) "
        "VALUES ($1, $2, $2 || '_expr', '{\"universe\": \"TOP3000\"}'::jsonb) RETURNING id",
        user_id,
        name,
    )


async def _make_run(conn, alpha_id: int, trigger_type: str = "manual", status: str = "success") -> int:
    return await conn.fetchval(
        "INSERT INTO alpha_runs (alpha_id, trigger_type, status) VALUES ($1, $2, $3) RETURNING id",
        alpha_id,
        trigger_type,
        status,
    )


@pytest.mark.asyncio
async def test_state_matrix(conn):
    uid = await _make_user(conn, "u_matrix")

    a_draft = await _make_alpha(conn, uid, "a_draft")

    a_sim = await _make_alpha(conn, uid, "a_sim")
    await _make_run(conn, a_sim, trigger_type="manual", status="success")

    a_sub = await _make_alpha(conn, uid, "a_sub")
    r_is_sub = await _make_run(conn, a_sub, trigger_type="manual", status="success")
    sub_id_3 = await conn.fetchval(
        """
        INSERT INTO research.alpha_submission (
            alpha_id, submitted_at, job_id, is_run_id, stage, updated_at
        ) VALUES ($1, now(), $2, $3, 'is', now()) RETURNING id
        """,
        a_sub, uuid.uuid4(), r_is_sub,
    )

    a_os = await _make_alpha(conn, uid, "a_os")
    r_is_os = await _make_run(conn, a_os, trigger_type="manual", status="success")
    r_os_os = await _make_run(conn, a_os, trigger_type="os_validation", status="running")
    sub_id_2 = await conn.fetchval(
        """
        INSERT INTO research.alpha_submission (
            alpha_id, submitted_at, job_id, is_run_id, os_run_id, stage, updated_at
        ) VALUES ($1, now(), $2, $3, $4, 'os', now()) RETURNING id
        """,
        a_os, uuid.uuid4(), r_is_os, r_os_os,
    )

    a_rej = await _make_alpha(conn, uid, "a_rej")
    r_is_rej = await _make_run(conn, a_rej, trigger_type="manual", status="success")
    sub_id_4 = await conn.fetchval(
        """
        INSERT INTO research.alpha_submission (
            alpha_id, submitted_at, job_id, is_run_id, stage, verdict, decided_at, updated_at
        ) VALUES ($1, now() - interval '1 hour', $2, $3, 'is', 'rejected', now(), now()) RETURNING id
        """,
        a_rej, uuid.uuid4(), r_is_rej,
    )

    a_live = await _make_alpha(conn, uid, "a_live")
    r_is_live = await _make_run(conn, a_live, trigger_type="manual", status="success")
    r_os_live = await _make_run(conn, a_live, trigger_type="os_validation", status="success")
    sub_id_1 = await conn.fetchval(
        """
        INSERT INTO research.alpha_submission (
            alpha_id, submitted_at, job_id, is_run_id, os_run_id, stage, verdict, decided_at, updated_at
        ) VALUES ($1, now() - interval '2 days', $2, $3, $4, 'pool', 'admitted', now() - interval '1 day', now()) RETURNING id
        """,
        a_live, uuid.uuid4(), r_is_live, r_os_live,
    )
    await conn.execute(
        """
        INSERT INTO pool.member (alpha_id, admitted_on, frozen_at, left_on)
        VALUES ($1, CURRENT_DATE - 1, now() - interval '1 day', NULL)
        ON CONFLICT (alpha_id) DO UPDATE SET left_on = NULL
        """,
        a_live,
    )

    a_decom = await _make_alpha(conn, uid, "a_decom")
    r_is_decom = await _make_run(conn, a_decom, trigger_type="manual", status="success")
    r_os_decom = await _make_run(conn, a_decom, trigger_type="os_validation", status="success")
    sub_id_5 = await conn.fetchval(
        """
        INSERT INTO research.alpha_submission (
            alpha_id, submitted_at, job_id, is_run_id, os_run_id, stage, verdict, decided_at, updated_at
        ) VALUES ($1, now() - interval '10 days', $2, $3, $4, 'pool', 'admitted', now() - interval '9 days', now()) RETURNING id
        """,
        a_decom, uuid.uuid4(), r_is_decom, r_os_decom,
    )
    await conn.execute(
        """
        INSERT INTO pool.member (alpha_id, admitted_on, frozen_at, left_on)
        VALUES ($1, CURRENT_DATE - 9, now() - interval '9 days', CURRENT_DATE - 3)
        ON CONFLICT (alpha_id) DO UPDATE SET left_on = CURRENT_DATE - 3
        """,
        a_decom,
    )

    rows = await conn.fetch(
        "SELECT alpha_id, state, since, last_submission_id FROM research.alpha_state WHERE alpha_id = ANY($1)",
        [a_draft, a_sim, a_sub, a_os, a_rej, a_live, a_decom],
    )
    state_by_id = {r["alpha_id"]: r for r in rows}

    assert state_by_id[a_live]["state"] == "live"
    assert state_by_id[a_live]["last_submission_id"] == sub_id_1

    assert state_by_id[a_os]["state"] == "os_testing"
    assert state_by_id[a_os]["last_submission_id"] == sub_id_2

    assert state_by_id[a_sub]["state"] == "submitted"
    assert state_by_id[a_sub]["last_submission_id"] == sub_id_3

    assert state_by_id[a_rej]["state"] == "rejected"
    assert state_by_id[a_rej]["last_submission_id"] == sub_id_4

    assert state_by_id[a_decom]["state"] == "decommissioned"
    assert state_by_id[a_decom]["last_submission_id"] == sub_id_5

    assert state_by_id[a_sim]["state"] == "simulated"
    assert state_by_id[a_sim]["last_submission_id"] is None

    assert state_by_id[a_draft]["state"] == "draft"
    assert state_by_id[a_draft]["last_submission_id"] is None


@pytest.mark.asyncio
async def test_dryrun_v2_counts():
    import asyncpg
    try:
        conn = await asyncpg.connect("postgresql://alpha:alpha_password@localhost:5432/v2_dry")
        await conn.execute("SET search_path = research, pool, auth, community, public")
    except Exception:
        pytest.skip("v2_dry không tồn tại hoặc không kết nối được")
    try:
        sub_count = await conn.fetchval("SELECT count(*) FROM research.alpha_submission")
        assert sub_count == 40, f"alpha_submission expected 40, got {sub_count}"

        member_count = await conn.fetchval("SELECT count(*) FROM pool.member")
        assert member_count == 15, f"pool.member expected 15, got {member_count}"

        left_count = await conn.fetchval("SELECT count(*) FROM pool.member WHERE left_on IS NOT NULL")
        assert left_count == 10, f"left_on NOT NULL expected 10, got {left_count}"

        live_member_count = await conn.fetchval("SELECT count(*) FROM pool.member WHERE left_on IS NULL")
        assert live_member_count == 5, f"left_on IS NULL expected 5, got {live_member_count}"

        legacy_exists = await conn.fetchval(
            "SELECT count(*) FROM information_schema.tables WHERE table_schema IN ('research', 'pool', 'public') AND table_name = 'alpha_legacy_state'"
        )
        assert legacy_exists == 0, f"alpha_legacy_state must not exist, found {legacy_exists}"

        state_rows = await conn.fetch(
            "SELECT state, count(*) as n FROM research.alpha_state GROUP BY state ORDER BY state"
        )
        counts = {r["state"]: r["n"] for r in state_rows}
        assert counts.get("live") == 5, f"live expected 5, got {counts.get('live')}"
        assert counts.get("decommissioned") == 10, f"decommissioned expected 10, got {counts.get('decommissioned')}"
        assert counts.get("rejected") == 25, f"rejected expected 25, got {counts.get('rejected')}"
        assert counts.get("simulated") == 476, f"simulated expected 476, got {counts.get('simulated')}"
        assert counts.get("draft") == 28, f"draft expected 28, got {counts.get('draft')}"
        total = sum(counts.values())
        assert total == 544, f"total expected 544, got {total}"
    finally:
        await conn.close()

