import inspect
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Awaitable, Callable

from app.db.alpha_filters import build_filter_sql

SUBMIT_LOCK_NS: int = 8_100_002


@dataclass
class AlphaRow:
    id: int
    user_id: int
    name: str
    expression: str
    compiled_artifact: dict
    settings: dict
    created_at: datetime
    updated_at: datetime
    tags: list[str] = field(default_factory=list)
    status: str = "draft"
    submitted_run_id: int | None = None
    metrics: Any = None

    @property
    def owner_id(self) -> int:
        return self.user_id

    @property
    def raw_code(self) -> str:
        return self.expression

    @property
    def description(self) -> str | None:
        return self.expression

    @property
    def code(self) -> dict:
        return self.compiled_artifact

    @property
    def is_valid(self) -> bool:
        return bool(self.compiled_artifact.get("is_valid", True))


async def create_or_get_alpha(
    conn,
    *,
    user_id: int,
    name: str,
    expression: str,
    tags: list[str] | None = None,
    settings: dict | None = None,
    description: str | None = None,
    compile: Callable[[int], dict] | Callable[[int], Awaitable[dict]] | None = None,
) -> tuple[AlphaRow, bool]:
    from app.services.alpha_identity import complete_settings

    clean_expr = expression.strip()
    full_settings = complete_settings(settings or {})
    tags_list = tags or []

    async with conn.transaction():
        row = await conn.fetchrow(
            r"""
            INSERT INTO research.alpha (user_id, name, expression, compiled_artifact, settings)
            VALUES ($1, $2, $3, '{}'::jsonb, $4::jsonb)
            ON CONFLICT (user_id, md5(regexp_replace(btrim(expression), '\s+', ' ', 'g')), settings)
            DO NOTHING
            RETURNING id, created_at, updated_at
            """,
            user_id,
            name,
            clean_expr,
            full_settings,
        )

        if row is not None:
            new_id = row["id"]
            created_at = row["created_at"]
            updated_at = row["updated_at"]

            artifact = {}
            if compile is not None:
                if inspect.iscoroutinefunction(compile):
                    artifact = await compile(new_id)
                else:
                    res = compile(new_id)
                    if inspect.isawaitable(res):
                        artifact = await res
                    else:
                        artifact = res
            elif clean_expr:
                try:
                    from app.services.dsl import compile_and_wrap
                    artifact = compile_and_wrap(clean_expr, alpha_id=str(new_id))
                except Exception:
                    artifact = {}

            if artifact is None:
                artifact = {}

            artifact_json = json.dumps(artifact)
            await conn.execute(
                """
                UPDATE research.alpha
                SET compiled_artifact = $2::jsonb, updated_at = NOW()
                WHERE id = $1
                """,
                new_id,
                artifact_json,
            )

            clean_tags = sorted(list({t.strip() for t in tags_list if t and t.strip()}))
            for tag in clean_tags:
                await conn.execute(
                    "INSERT INTO research.alpha_tag (alpha_id, tag) VALUES ($1, $2) ON CONFLICT DO NOTHING",
                    new_id,
                    tag,
                )


            return (
                AlphaRow(
                    id=new_id,
                    user_id=user_id,
                    name=name,
                    expression=clean_expr,
                    compiled_artifact=artifact,
                    settings=full_settings,
                    created_at=created_at,
                    updated_at=updated_at,
                    tags=clean_tags,
                    status="draft",
                ),
                True,
            )

        existing = await conn.fetchrow(
            r"""
            SELECT a.id, a.user_id, a.name, a.expression, a.compiled_artifact, a.settings,
                   a.created_at, a.updated_at,
                   COALESCE(ast.state, 'draft') AS status,
                   sub.is_run_id AS submitted_run_id
            FROM research.alpha a
            LEFT JOIN research.alpha_state ast ON ast.alpha_id = a.id
            LEFT JOIN research.alpha_submission sub ON sub.id = ast.last_submission_id
            WHERE a.user_id = $1
              AND md5(regexp_replace(btrim(a.expression), '\s+', ' ', 'g')) = md5(regexp_replace(btrim($2), '\s+', ' ', 'g'))
              AND a.settings = $3::jsonb
            """,
            user_id,
            clean_expr,
            full_settings,
        )
        if existing is None:
            raise RuntimeError("Không tìm thấy alpha sau khi đụng unique index")

        tag_rows = await conn.fetch(
            "SELECT tag FROM research.alpha_tag WHERE alpha_id = $1 ORDER BY tag",
            existing["id"],
        )
        tags_list = [r["tag"] for r in tag_rows]

        artifact = existing["compiled_artifact"]
        if isinstance(artifact, str):
            artifact = json.loads(artifact)
        sett = existing["settings"]
        if isinstance(sett, str):
            sett = json.loads(sett)

        return (
            AlphaRow(
                id=existing["id"],
                user_id=existing["user_id"],
                name=existing["name"],
                expression=existing["expression"],
                compiled_artifact=artifact,
                settings=sett,
                created_at=existing["created_at"],
                updated_at=existing["updated_at"],
                tags=tags_list,
                status=existing["status"],
                submitted_run_id=existing["submitted_run_id"],
            ),
            False,
        )


async def _load_metrics_for_alpha(conn, alpha_id: int):
    try:
        from app.db import run_result as rr_repo
        from app.db import runs as runs_repo

        latest = await rr_repo.latest_metrics_for_alpha(conn, alpha_id)
        if latest is not None:
            run = await runs_repo.get_run(conn, latest.run_id)
            fit_rating = None
            if latest.fitness is not None:
                fv = float(latest.fitness)
                if fv >= 2.5:
                    fit_rating = "Spectacular"
                elif fv >= 2.0:
                    fit_rating = "Excellent"
                elif fv >= 1.5:
                    fit_rating = "Good"
                elif fv >= 1.0:
                    fit_rating = "Average"
                else:
                    fit_rating = "Needs Improvement"
            return type(
                "AlphaMetricsRow",
                (),
                {
                    "sharpe": latest.sharpe,
                    "returns": latest.returns,
                    "max_drawdown": latest.mdd,
                    "fitness": latest.fitness,
                    "margin": latest.margin,
                    "fitness_rating": fit_rating,
                    "yearly_metrics": latest.yearly_metrics,
                    "turnover": latest.turnover,
                    "daily_returns": latest.daily_returns,
                    "universe": run.universe if run else None,
                    "book_size": (run.settings or {}).get("book_size") if run else None,
                },
            )()
    except Exception:
        pass
    return None


async def get_alpha(conn, alpha_id: int) -> AlphaRow | None:
    rec = await conn.fetchrow(
        """
        SELECT a.id, a.user_id, a.name, a.expression, a.compiled_artifact, a.settings,
               a.created_at, a.updated_at,
               COALESCE(ast.state, 'draft') AS status,
               sub.is_run_id AS submitted_run_id,
               COALESCE(array_agg(t.tag ORDER BY t.tag) FILTER (WHERE t.tag IS NOT NULL), '{}') AS tags
        FROM research.alpha a
        LEFT JOIN research.alpha_state ast ON ast.alpha_id = a.id
        LEFT JOIN research.alpha_submission sub ON sub.id = ast.last_submission_id
        LEFT JOIN research.alpha_tag t ON t.alpha_id = a.id
        WHERE a.id = $1
        GROUP BY a.id, ast.state, sub.is_run_id
        """,
        alpha_id,
    )
    if rec is None:
        return None

    artifact = rec["compiled_artifact"]
    if isinstance(artifact, str):
        artifact = json.loads(artifact)
    sett = rec["settings"]
    if isinstance(sett, str):
        sett = json.loads(sett)

    metrics = await _load_metrics_for_alpha(conn, alpha_id)

    return AlphaRow(
        id=rec["id"],
        user_id=rec["user_id"],
        name=rec["name"],
        expression=rec["expression"],
        compiled_artifact=artifact,
        settings=sett,
        created_at=rec["created_at"],
        updated_at=rec["updated_at"],
        tags=list(rec["tags"]),
        status=rec["status"],
        submitted_run_id=rec["submitted_run_id"],
        metrics=metrics,
    )


async def latest_version(conn, alpha_id: int) -> AlphaRow | None:
    return await get_alpha(conn, alpha_id)


async def list_alphas(
    conn,
    *,
    user_id: int | None = None,
    limit: int = 100,
    offset: int = 0,
    state: str | None = None,
    status: str | None = None,
    exclude_status: str | None = None,
    submitted: bool | None = None,
    q: str | None = None,
    sort: str = "created_at",
    order: str = "desc",
    skip: int | None = None,
    filters: list | None = None,
) -> list[AlphaRow]:
    if skip is not None:
        offset = skip

    filter_state = state or status

    wheres = []
    params = []
    idx = 1

    if user_id is not None:
        wheres.append(f"a.user_id = ${idx}")
        params.append(user_id)
        idx += 1

    if filter_state is not None:
        wheres.append(f"ast.state = ${idx}")
        params.append(filter_state)
        idx += 1

    if exclude_status is not None:
        wheres.append(f"ast.state != ${idx}")
        params.append(exclude_status)
        idx += 1

    if submitted is True:
        wheres.append("ast.last_submission_id IS NOT NULL")
    elif submitted is False:
        wheres.append("ast.last_submission_id IS NULL")

    if q:
        wheres.append(f"(a.name ILIKE ${idx} OR a.expression ILIKE ${idx})")
        params.append(f"%{q}%")
        idx += 1

    if filters:
        filter_sql, filter_params = build_filter_sql(filters, idx)
        wheres.extend(filter_sql)
        params.extend(filter_params)
        idx += len(filter_params)

    where_clause = ("WHERE " + " AND ".join(wheres)) if wheres else ""
    sort_col = {
        "created_at": "a.created_at",
        "updated_at": "a.updated_at",
        "name": "a.name",
    }.get(sort, "a.created_at")
    sort_dir = "ASC" if order.lower() == "asc" else "DESC"

    query = f"""
        SELECT a.id, a.user_id, a.name, a.expression, a.compiled_artifact, a.settings,
               a.created_at, a.updated_at,
               COALESCE(ast.state, 'draft') AS status,
               sub.is_run_id AS submitted_run_id,
               COALESCE(array_agg(t.tag ORDER BY t.tag) FILTER (WHERE t.tag IS NOT NULL), '{{}}') AS tags
        FROM research.alpha a
        LEFT JOIN research.alpha_state ast ON ast.alpha_id = a.id
        LEFT JOIN research.alpha_submission sub ON sub.id = ast.last_submission_id
        LEFT JOIN research.alpha_tag t ON t.alpha_id = a.id
        {where_clause}
        GROUP BY a.id, ast.state, sub.is_run_id
        ORDER BY {sort_col} {sort_dir}, a.id {sort_dir}
        LIMIT ${idx} OFFSET ${idx + 1}
    """
    params.extend([limit, offset])

    rows = await conn.fetch(query, *params)
    result = []
    for r in rows:
        artifact = r["compiled_artifact"]
        if isinstance(artifact, str):
            artifact = json.loads(artifact)
        sett = r["settings"]
        if isinstance(sett, str):
            sett = json.loads(sett)
        metrics = await _load_metrics_for_alpha(conn, r["id"])
        result.append(
            AlphaRow(
                id=r["id"],
                user_id=r["user_id"],
                name=r["name"],
                expression=r["expression"],
                compiled_artifact=artifact,
                settings=sett,
                created_at=r["created_at"],
                updated_at=r["updated_at"],
                tags=list(r["tags"]),
                status=r["status"],
                submitted_run_id=r["submitted_run_id"],
                metrics=metrics,
            )
        )
    return result


async def count_alphas(
    conn,
    *,
    user_id: int | None = None,
    status: str | None = None,
    exclude_status: str | None = None,
    submitted: bool | None = None,
    q: str | None = None,
    filters: list | None = None,
) -> int:
    wheres = []
    params = []
    idx = 1

    if user_id is not None:
        wheres.append(f"a.user_id = ${idx}")
        params.append(user_id)
        idx += 1

    if status is not None:
        filter_state = "simulated" if status in ("draft", "unvalidated") else status
        wheres.append(f"ast.state = ${idx}")
        params.append(filter_state)
        idx += 1

    if exclude_status is not None:
        wheres.append(f"ast.state != ${idx}")
        params.append(exclude_status)
        idx += 1

    if submitted is True:
        wheres.append("ast.last_submission_id IS NOT NULL")
    elif submitted is False:
        wheres.append("ast.last_submission_id IS NULL")

    if q:
        wheres.append(f"(a.name ILIKE ${idx} OR a.expression ILIKE ${idx})")
        params.append(f"%{q}%")
        idx += 1

    if filters:
        filter_sql, filter_params = build_filter_sql(filters, idx)
        wheres.extend(filter_sql)
        params.extend(filter_params)
        idx += len(filter_params)

    where_sql = ("WHERE " + " AND ".join(wheres)) if wheres else ""
    query = f"""
        SELECT COUNT(*)
        FROM research.alpha a
        LEFT JOIN research.alpha_state ast ON ast.alpha_id = a.id
        {where_sql}
    """
    return await conn.fetchval(query, *params)


async def update_alpha(
    conn,
    alpha_id: int,
    *,
    name: str | None = None,
    tags: list[str] | None = None,
    **kwargs,
) -> AlphaRow | None:
    if len(kwargs) == 1 and "changes" in kwargs and isinstance(kwargs["changes"], dict):
        changes = kwargs["changes"]
        name = changes.get("name", name)
        if "tags" in changes:
            tags = changes.get("tags")
        forbidden = set(changes.keys()) - {"name", "tags", "is_valid"}
        if forbidden:
            raise ValueError(f"Không thể sửa các trường: {forbidden}")

    if "expression" in kwargs or "settings" in kwargs:
        raise ValueError("Công thức và settings không sửa được")

    async with conn.transaction():
        alpha = await get_alpha(conn, alpha_id)
        if alpha is None:
            return None

        if name is not None:
            await conn.execute(
                "UPDATE research.alpha SET name = $2, updated_at = NOW() WHERE id = $1",
                alpha_id,
                name,
            )

        if tags is not None:
            await conn.execute("DELETE FROM research.alpha_tag WHERE alpha_id = $1", alpha_id)
            clean_tags = sorted(list({t.strip() for t in tags if t and t.strip()}))
            for tag in clean_tags:
                await conn.execute(
                    "INSERT INTO research.alpha_tag (alpha_id, tag) VALUES ($1, $2) ON CONFLICT DO NOTHING",
                    alpha_id,
                    tag,
                )

        return await get_alpha(conn, alpha_id)


from app.db.submission import (
    SUBMIT_LOCK_NS,
    submit_guard,
    submit_rejection_reason,
)
