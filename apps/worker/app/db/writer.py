from __future__ import annotations

from typing import Any

_FIELD_RENAME = {"max_drawdown": "mdd", "win_rate": "hitrate"}


async def set_run_status(conn, run_id: int, status: str,
                         error_msg: str | None = None) -> None:
    await conn.execute(
        "update alpha_runs set status = $1, error_msg = $2, updated_at = now(), "
        "started_at = case when $1 = 'running' then now() else started_at end, "
        "ended_at = case when $1 in ('success','failed','cancelled') then now() else ended_at end "
        "where id = $3",
        status, error_msg, run_id,
    )


def _changed_rows(res) -> bool:
    if res is None:
        return False
    if isinstance(res, str):
        parts = res.split()
        if len(parts) >= 2 and parts[-1].isdigit():
            return int(parts[-1]) > 0
    return bool(res)


async def claim_run(conn, run_id: int) -> bool:
    res = await conn.execute(
        "update alpha_runs set status = 'running', error_msg = null, "
        "started_at = now(), updated_at = now() "
        "where id = $1 and status in ('queued', 'running')",
        run_id,
    )
    return _changed_rows(res)


async def fail_active_run(conn, run_id: int, error_msg: str) -> bool:
    res = await conn.execute(
        "update alpha_runs set status = 'failed', error_msg = $1, "
        "ended_at = now(), updated_at = now() "
        "where id = $2 and status in ('queued', 'running')",
        error_msg, run_id,
    )
    return _changed_rows(res)


async def record_run_metadata(
    conn,
    run_id: int,
    *,
    source_snapshot_ids: dict | None = None,
    data_build_id: str | None = None,
    dsl_version: str | None = None,
    operator_registry_version: str | None = None,
    catalog_version: str | None = None,
    anchor_date: dt.date | None = None,
    portfolio_rule_version: str | None = None,
) -> None:
    import json
    snap_ids_val = (
        json.dumps(source_snapshot_ids)
        if isinstance(source_snapshot_ids, (dict, list))
        else source_snapshot_ids
    )
    await conn.execute(
        """
        UPDATE alpha_runs
           SET source_snapshot_ids = coalesce($2::jsonb, source_snapshot_ids),
               data_build_id = coalesce($3, data_build_id),
               dsl_version = coalesce($4, dsl_version),
               operator_registry_version = coalesce($5, operator_registry_version),
               catalog_version = coalesce($6, catalog_version),
               anchor_date = coalesce($7, anchor_date),
               portfolio_rule_version = coalesce($8, portfolio_rule_version),
               updated_at = now()
         WHERE id = $1
        """,
        run_id,
        snap_ids_val,
        data_build_id,
        dsl_version,
        operator_registry_version,
        catalog_version,
        anchor_date,
        portfolio_rule_version,
    )


async def write_result(conn, run_id: int, row: dict[str, Any]) -> None:
    async with conn.transaction():
        from app.db.run_result import WRITABLE, upsert_result

        await conn.execute(
            """
            UPDATE alpha_runs
               SET status = 'success',
                   ended_at = now(),
                   updated_at = now()
             WHERE id = $1
            """,
            run_id,
        )

        prv = row.get("portfolio_rule_version")
        if not prv and isinstance(row.get("settings_resolved"), dict):
            prv = row["settings_resolved"].get("portfolio_rule_version")

        await record_run_metadata(
            conn,
            run_id,
            source_snapshot_ids=row.get("source_snapshot_ids"),
            data_build_id=row.get("data_build_id"),
            dsl_version=row.get("dsl_version"),
            operator_registry_version=row.get("operator_registry_version"),
            catalog_version=row.get("catalog_version"),
            anchor_date=row.get("anchor_date"),
            portfolio_rule_version=prv,
        )

        translated = {
            _FIELD_RENAME.get(k, k): v
            for k, v in row.items()
            if _FIELD_RENAME.get(k, k) in WRITABLE
        }
        await upsert_result(conn, run_id=run_id, row=translated)


async def upsert_os_run(conn, *, alpha_id: int, job_id: str | Any, universe: str | None = None,
                        settings: dict | None = None, start=None, end=None, **kwargs) -> int:
    import uuid
    try:
        jid = uuid.UUID(str(job_id)) if not isinstance(job_id, uuid.UUID) else job_id
    except ValueError:
        jid = job_id
    return await conn.fetchval(
        "insert into alpha_runs (alpha_id, trigger_type, status, job_id) "
        "values ($1, 'os_validation', 'running', $2) "
        "on conflict (job_id) do update set status = 'running', updated_at = now() "
        "returning id",
        alpha_id, jid,
    )
