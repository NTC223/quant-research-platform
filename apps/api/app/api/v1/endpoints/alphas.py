import asyncio
from typing import Annotated, Literal
import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
import asyncpg
from app.db.pool import get_conn, get_pool
from app.db.alpha import AlphaRow as Alpha
from app.schemas.alpha import AlphaStatus
from app.db.users import UserRow as User
from app.schemas.alpha import (
    AlphaCreate,
    AlphaUpdate,
    AlphaResponse,
    AlphaListResponse,
    ValidateRequest,
    ValidateResponse,
    CatalogResponse,
    SubmitResponse,
    SubmissionResponse,
    ValidationResult,
    redact_os,
)
from pydantic import TypeAdapter, ValidationError

from app.api.v1.endpoints.users import get_current_user
from app.db.alpha_filters import AlphaFilter, build_filter_sql, filter_options
from app.crud.alpha import (
    get_alpha,
    get_alphas,
    count_alphas,
    create_alpha,
    create_or_get_alpha_with_status,
    update_alpha,
)
from app.services.dsl import compile_and_wrap
from app.deps.catalog import get_catalog, get_registry, get_catalog_version
import app.events.kafka_producer as kafka_producer_mod
from app.events.kafka_producer import IO_TIMEOUT_SECONDS, KafkaProducer, get_kafka_producer
from app.db.alpha import latest_version, submit_guard, submit_rejection_reason
from app.db.runs import latest_run_by_trigger, get_run
from app.services.universe_registry import get_universe, UnknownUniverseError
from app.db.challenge import user_level

_background_tasks: set[asyncio.Task] = set()

_THRESHOLDS = {
    "sharpe_cutoff": 1.25,
    "fitness_cutoff": 1.0,
    "turnover_min": 0.01,
    "turnover_max": 0.70,
    "min_overlap_days": 252,
}

_DEFAULT_SETTINGS = {
    "delay": 1,
    "decay": 0,
    "truncation": 0.08,
    "neutralization": "market",
    "pasteurize": "on",
    "nan_handling": "off",
    "book_size": 20_000_000.0,
    "test_period_years": 0,
}

router = APIRouter()


@router.post("/validate", response_model=ValidateResponse)
async def validate_alpha(
    body: ValidateRequest,
    current_user: User = Depends(get_current_user),
) -> ValidateResponse:
    wrapped = compile_and_wrap(body.raw_code, alpha_id="validate")
    deps = wrapped.get("artifact", {}).get("dependencies") if wrapped["is_valid"] else None
    return ValidateResponse(
        is_valid=wrapped["is_valid"],
        diagnostics=wrapped["diagnostics"],
        warnings=wrapped["warnings"],
        dependencies=deps,
    )


@router.get("/catalog", response_model=CatalogResponse)
async def get_catalog_endpoint(
    current_user: User = Depends(get_current_user),
) -> CatalogResponse:
    cat, reg = get_catalog(), get_registry()
    fields = [
        {
            "name": s.name,
            "value_type": s.value_type.value,
            "grain": s.grain.value,
            "unit": s.unit,
            "description": s.description,
        }
        for s in cat.specs().values()
    ]
    operators = [
        {
            "name": (o := reg.resolve(n)).name,
            "signature": o.signature,
            "description": o.description,
            "category": o.category.value,
        }
        for n in sorted(reg.names())
    ]
    return CatalogResponse(
        catalog_version=get_catalog_version(), fields=fields, operators=operators
    )


def _parse_filters(raw: str | None) -> list[AlphaFilter] | None:
    if not raw:
        return None
    try:
        filters = TypeAdapter(list[AlphaFilter]).validate_json(raw)
        if len(filters) > 30:
            raise ValueError("Tối đa 30 điều kiện lọc")
        build_filter_sql(filters, 1)
    except (ValueError, ValidationError) as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"filters không hợp lệ: {e}")
    return filters


@router.get("/filter-options")
async def get_filter_options(
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> dict[str, list[str]]:
    return await filter_options(db, current_user.id)


@router.get("/", response_model=AlphaListResponse)
async def list_alphas(
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
    status_filter: AlphaStatus | None = None,
    exclude_status: AlphaStatus | None = None,
    submitted: bool | None = None,
    owner_id: int | None = None,
    q: Annotated[str | None, Query(max_length=255)] = None,
    sort: Literal["created_at", "updated_at", "name"] = "created_at",
    order: Literal["asc", "desc"] = "desc",
    filters: Annotated[str | None, Query(max_length=4000)] = None,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> AlphaListResponse:
    parsed_filters = _parse_filters(filters)
    effective_owner = current_user.id if owner_id is None else owner_id
    if effective_owner != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to list alphas of another user",
        )

    skip = (page - 1) * size
    status_value = status_filter.value if status_filter else None
    exclude_status_value = exclude_status.value if exclude_status else None
    items = await get_alphas(
        db,
        user_id=effective_owner,
        status=status_value,
        exclude_status=exclude_status_value,
        submitted=submitted,
        q=q,
        sort=sort,
        order=order,
        skip=skip,
        limit=size,
        filters=parsed_filters,
    )
    total = await count_alphas(
        db, user_id=effective_owner, status=status_value,
        exclude_status=exclude_status_value, submitted=submitted, q=q, filters=parsed_filters,
    )

    pages = (total + size - 1) // size if total > 0 else 1

    return AlphaListResponse(
        items=items,
        total=total,
        page=page,
        size=size,
        pages=pages,
    )


@router.get("/{alpha_id}", response_model=AlphaResponse)
async def get_alpha_by_id(
    alpha_id: int,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> Alpha:
    alpha = await get_alpha(db, alpha_id)
    if not alpha:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Alpha not found",
        )
    if alpha.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not enough permissions",
        )
    return alpha


@router.post("/", response_model=AlphaResponse, status_code=status.HTTP_201_CREATED)
async def create_new_alpha(
    alpha_in: AlphaCreate,
    response: Response,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> Alpha:
    row, created = await create_or_get_alpha_with_status(db, alpha_in, current_user.id)
    if not created:
        response.status_code = status.HTTP_200_OK
    return row


@router.patch("/{alpha_id}", response_model=AlphaResponse)
async def update_existing_alpha(
    alpha_id: int,
    alpha_in: AlphaUpdate,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> Alpha:
    alpha = await get_alpha(db, alpha_id)
    if not alpha:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Alpha not found",
        )

    if alpha.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to update this alpha",
        )

    updated_alpha = await update_alpha(db, alpha, alpha_in)
    return updated_alpha


_REJECTION_MESSAGES = {
    "already_submitted": "Alpha has already been submitted",
    "not_simulated": "Alpha has not been simulated",
    "is_gate_failed": "In-sample gate validation failed",
    "self_correlation_missing": "Self-correlation check has not been completed",
    "self_correlation_failed": "Self-correlation check failed",
    "self_correlation_stale": "Self-correlation check is stale; please re-run self-correlation",
}


async def _after_submit_won(
    conn: asyncpg.Connection,
    *,
    alpha_id: int,
    run_id: int,
    user_id: int,
    job_id: uuid.UUID,
    u_spec,
) -> dict:
    settings = {
        "universe": u_spec.name,
        **_DEFAULT_SETTINGS,
    }
    thresholds = {
        **_THRESHOLDS,
        "min_instruments": u_spec.min_instruments,
        "min_days_ratio": u_spec.min_days_ratio,
        "corr_threshold": u_spec.corr_threshold,
        "corr_window_years": u_spec.corr_window_years,
        "corr_sharpe_margin": u_spec.corr_sharpe_margin,
    }
    return {
        "job_id": str(job_id),
        "alpha_id": alpha_id,
        "is_run_id": run_id,
        "submitted_by": str(user_id),
        "submitted_at": datetime.now(timezone.utc).isoformat(),
        "settings": settings,
        "thresholds": thresholds,
    }


async def _phat_su_kien_submit_sau_response(
    kafka: KafkaProducer,
    alpha_id: int,
    job_id: str,
    payload: dict,
) -> None:
    timeout = min(
        IO_TIMEOUT_SECONDS,
        getattr(kafka_producer_mod, "IO_TIMEOUT_SECONDS", IO_TIMEOUT_SECONDS),
    )

    async def _xac_nhan_hien_dien() -> bool:
        pool = get_pool()
        async with pool.acquire() as conn:
            while True:
                row = await conn.fetchrow(
                    "select alpha_id from research.alpha_submission where alpha_id = $1 and job_id = $2::uuid",
                    alpha_id,
                    job_id,
                )
                if row is not None:
                    return True
                await asyncio.sleep(0.01)

    try:
        await asyncio.wait_for(_xac_nhan_hien_dien(), timeout=timeout)
    except asyncio.TimeoutError:
        import structlog
        structlog.get_logger().error(
            "alphas.alpha_not_submitted_timeout",
            alpha_id=alpha_id,
            timeout=timeout,
        )
        return
    except Exception as e:
        import structlog
        structlog.get_logger().error(
            "alphas.verify_alpha_failed",
            alpha_id=alpha_id,
            error=str(e),
        )
        return

    try:
        await kafka.publish_submission_job(job_id=job_id, data=payload)
    except Exception as e:
        import structlog
        structlog.get_logger().error(
            "kafka.publish_submission_failed",
            alpha_id=alpha_id,
            job_id=job_id,
            error=str(e),
        )
        try:
            from app.db import submission as submission_repo
            pool = get_pool()
            async with pool.acquire() as c:
                await submission_repo.record_last_error(c, alpha_id=alpha_id, error=str(e))
        except Exception as pg_err:
            structlog.get_logger().error(
                "alphas.record_last_error_failed",
                alpha_id=alpha_id,
                error=str(pg_err),
            )
            return


@router.post("/{alpha_id}/submit", response_model=SubmitResponse, status_code=status.HTTP_202_ACCEPTED)
async def submit_alpha(
    alpha_id: int,
    db: asyncpg.Connection = Depends(get_conn),
    kafka: KafkaProducer = Depends(get_kafka_producer),
    current_user: User = Depends(get_current_user),
) -> SubmitResponse:
    alpha = await get_alpha(db, alpha_id)
    if alpha is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alpha not found")
    if alpha.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to use this alpha",
        )

    st = alpha.settings if isinstance(alpha.settings, dict) else {}
    raw_universe = st.get("universe") or "TOP3000"

    try:
        u_spec = get_universe(raw_universe)
    except UnknownUniverseError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error": "unknown_universe", "message": str(exc)},
        )

    job_id = uuid.uuid4()

    async with db.transaction():
        won = await submit_guard(db, alpha_id, user_id=current_user.id, job_id=job_id)
        if won is None:
            reason = await submit_rejection_reason(db, alpha_id, current_user.id)
            msg = _REJECTION_MESSAGES.get(reason, f"Submission rejected: {reason}")
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"error": reason, "message": msg},
            )
        ret_alpha_id, is_run_id = won
        payload = await _after_submit_won(
            db,
            alpha_id=ret_alpha_id,
            run_id=is_run_id,
            user_id=current_user.id,
            job_id=job_id,
            u_spec=u_spec,
        )

    task = asyncio.create_task(
        _phat_su_kien_submit_sau_response(
            kafka=kafka,
            alpha_id=ret_alpha_id,
            job_id=str(job_id),
            payload=payload,
        )
    )
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)

    return SubmitResponse(
        job_id=str(job_id),
        alpha_id=ret_alpha_id,
        is_run_id=is_run_id,
        status="submitted",
    )


@router.get("/{alpha_id}/submission", response_model=SubmissionResponse)
async def get_submission(
    alpha_id: int,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> SubmissionResponse:
    alpha = await get_alpha(db, alpha_id)
    if alpha is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alpha not found")
    if alpha.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to use this alpha",
        )

    user_lvl = await user_level(db, current_user.id)
    os_visible = (user_lvl == "gold")

    from app.db import submission as submission_repo

    sub = await submission_repo.latest(db, alpha.id)
    if sub is None or sub.reason is None:
        return SubmissionResponse(
            status=alpha.status,
            validation_result=None,
            os_visible=os_visible,
        )
    val_res = sub.reason
    if isinstance(val_res, str):
        try:
            val_res = json.loads(val_res)
        except Exception:
            val_res = None
    if isinstance(val_res, dict):
        try:
            val_res = ValidationResult.model_validate(val_res)
        except Exception:
            val_res = None
    redacted = redact_os(val_res, visible=os_visible)
    return SubmissionResponse(
        status=alpha.status,
        validation_result=redacted,
        os_visible=os_visible,
    )

