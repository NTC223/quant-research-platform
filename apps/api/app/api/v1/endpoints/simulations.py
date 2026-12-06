import asyncio
from typing import Annotated
import uuid

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.db.pool import get_conn, get_pool
from app.db.runs import RunRow as Simulation
from app.db.users import UserRow as User
from app.schemas.alpha import (
    SelfCorrelationDispatchResponse,
    SelfCorrelationRequest,
    SimulationCreate,
    SimulationResponse,
    SimulationResultResponse,
    SimulationListResponse,
    SimulationStatus,
)
from app.api.v1.endpoints.users import get_current_user
from app.crud.simulation import (
    get_simulation,
    get_simulations,
    count_simulations,
    create_simulation,
    update_simulation,
    cancel_simulation,
    to_response_dict,
)
import app.events.kafka_producer as kafka_producer_mod
from app.events.kafka_producer import IO_TIMEOUT_SECONDS, get_kafka_producer
from app.events.redis_state import get_redis_state
from app.services.dsl import ensure_fresh_valid, GateError

_background_tasks: set[asyncio.Task] = set()

router = APIRouter()


@router.get("/", response_model=SimulationListResponse)
async def list_simulations(
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
    alpha_id: int | None = None,
    status_filter: SimulationStatus | None = None,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> SimulationListResponse:
    status_value = status_filter.value if status_filter else None
    skip = (page - 1) * size
    items = await get_simulations(
        db,
        user_id=current_user.id,
        alpha_id=alpha_id,
        status=status_value,
        skip=skip,
        limit=size,
    )
    total = await count_simulations(
        db, user_id=current_user.id, alpha_id=alpha_id, status=status_value
    )

    pages = (total + size - 1) // size if total > 0 else 1

    return SimulationListResponse(
        items=[to_response_dict(item) for item in items],
        total=total,
        page=page,
        size=size,
        pages=pages,
    )


@router.get("/{simulation_id}", response_model=SimulationResponse)
async def get_simulation_by_id(
    simulation_id: int,
    db: asyncpg.Connection = Depends(get_conn),
    redis: Depends = Depends(get_redis_state),
    current_user: User = Depends(get_current_user),
) -> dict:
    simulation = await get_simulation(db, simulation_id)
    if not simulation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Simulation not found",
        )

    if simulation.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to view this simulation",
        )

    response = to_response_dict(simulation)

    redis_status = await redis.get_job_status(str(simulation_id))
    redis_progress = await redis.get_job_progress(str(simulation_id))
    if redis_status is not None:
        response["status"] = redis_status
    if redis_progress is not None:
        response["progress"] = redis_progress

    return response


@router.get("/{simulation_id}/result", response_model=SimulationResultResponse)
async def get_simulation_result(
    simulation_id: int,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
):
    simulation = await get_simulation(db, simulation_id)
    if not simulation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Simulation not found",
        )

    if simulation.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to view this simulation",
        )

    if simulation.status != "success":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Simulation not completed yet",
        )

    from app.crud.simulation import get_simulation_result as _get_result
    from app.crud.simulation import to_result_response_dict
    from app.db import alpha as alpha_repo
    from app.db import self_correlation as self_corr_repo
    from app.services.dsl import extract_unit_warnings

    result = await _get_result(db, simulation_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Simulation result not found")
    self_corr = await self_corr_repo.latest(db, simulation_id)
    response = to_result_response_dict(result, simulation=simulation, self_corr=self_corr)
    alpha = await alpha_repo.get_alpha(db, simulation.alpha_id)
    response["unit_warnings"] = extract_unit_warnings(alpha.compiled_artifact) if alpha else []
    return response


@router.post(
    "/{simulation_id}/self-correlation",
    response_model=SelfCorrelationDispatchResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def request_self_correlation(
    simulation_id: int,
    body: SelfCorrelationRequest,
    db: asyncpg.Connection = Depends(get_conn),
    kafka: Depends = Depends(get_kafka_producer),
    current_user: User = Depends(get_current_user),
) -> dict:
    simulation = await get_simulation(db, simulation_id)
    if not simulation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Simulation not found")
    if simulation.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to view this simulation",
        )
    if simulation.status != "success":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Simulation not completed yet",
        )

    from app.crud.simulation import get_simulation_result as _get_result
    result = await _get_result(db, simulation_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Simulation result not found")

    request_id = str(uuid.uuid4())
    await kafka.publish_self_correlation_requested(
        run_id=simulation_id,
        alpha_id=simulation.alpha_id,
        commit=body.commit,
        request_id=request_id,
        requested_by=current_user.id,
        candidate={
            "sharpe": result.values.get("sharpe"),
            "universe": (simulation.settings or {}).get("universe", "SP500") if isinstance(simulation.settings, dict) else "SP500",
            "anchor_date": (
                result.values["anchor_date"].isoformat()
                if hasattr(result.values.get("anchor_date"), "isoformat")
                else result.values.get("anchor_date")
            ),
        },
    )
    return {"request_id": request_id}


async def _phat_su_kien_sau_response(
    redis,
    kafka,
    sim_id_str: str,
    simulation: dict,
    fresh_code: dict,
    raw_code: str,
) -> None:
    sim_id = simulation["id"]
    timeout = min(
        IO_TIMEOUT_SECONDS,
        getattr(kafka_producer_mod, "IO_TIMEOUT_SECONDS", IO_TIMEOUT_SECONDS),
    )

    async def _xac_nhan_hien_dien() -> bool:
        pool = get_pool()
        async with pool.acquire() as conn:
            while True:
                row = await conn.fetchrow(
                    "select id from alpha_runs where id = $1", sim_id
                )
                if row is not None:
                    return True
                await asyncio.sleep(0.01)

    try:
        await asyncio.wait_for(_xac_nhan_hien_dien(), timeout=timeout)
    except asyncio.TimeoutError:
        import structlog
        structlog.get_logger().error(
            "simulations.run_not_found_timeout",
            simulation_id=sim_id,
            timeout=timeout,
        )
        return
    except Exception as e:
        import structlog
        structlog.get_logger().error(
            "simulations.verify_run_failed",
            simulation_id=sim_id,
            error=str(e),
        )
        return

    try:
        await redis.set_job_status(sim_id_str, "pending")
        await redis.set_job_progress(sim_id_str, 0)
        await redis.set_job_data(
            sim_id_str,
            {
                "alpha_id": simulation["alpha_id"],
                "user_id": simulation["user_id"],
                "universe": simulation["universe"],
                "start_date": simulation["start_date"],
                "end_date": simulation["end_date"],
            },
        )
    except Exception as e:
        import structlog
        structlog.get_logger().warning("redis.set_failed", simulation_id=sim_id, error=str(e))

    try:
        await kafka.publish_simulation_created(
            simulation_id=sim_id_str,
            data={
                "alpha_id": simulation["alpha_id"],
                "artifact": fresh_code.get("artifact"),
                "raw_code": raw_code,
                "user_id": simulation["user_id"],
                "universe": simulation["universe"],
                "start_date": simulation["start_date"],
                "end_date": simulation["end_date"],
                "settings": simulation["settings"],
            },
        )
    except Exception as e:
        import structlog
        structlog.get_logger().error(
            "kafka.publish_failed",
            simulation_id=sim_id,
            error=str(e),
        )
        try:
            pool = get_pool()
            async with pool.acquire() as c:
                await c.execute(
                    "update alpha_runs set status = 'failed', error_msg = $1, updated_at = now() "
                    "where id = $2",
                    str(e) or "Kafka publish failed",
                    int(sim_id_str),
                )
        except Exception as pg_err:
            structlog.get_logger().error(
                "simulations.update_status_failed",
                simulation_id=sim_id,
                error=str(pg_err),
            )
            return

        try:
            await redis.set_job_status(sim_id_str, "failed")
        except Exception as redis_err:
            structlog.get_logger().warning(
                "redis.set_failed",
                simulation_id=sim_id,
                error=str(redis_err),
            )


@router.post("/", response_model=SimulationResponse, status_code=status.HTTP_201_CREATED)
async def create_new_simulation(
    simulation_in: SimulationCreate,
    db: asyncpg.Connection = Depends(get_conn),
    kafka: Depends = Depends(get_kafka_producer),
    redis: Depends = Depends(get_redis_state),
    current_user: User = Depends(get_current_user),
) -> dict:
    from app.crud.alpha import get_alpha
    from app.services.alpha_identity import complete_settings
    from app.db.alpha import create_or_get_alpha

    alpha = await get_alpha(db, simulation_in.alpha_id)
    if not alpha:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Alpha not found",
        )

    if alpha.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to use this alpha",
        )

    s = complete_settings(simulation_in.settings.model_dump(mode="json"))
    effective_alpha = alpha
    if s != alpha.settings:
        from app.services.dsl import compile_and_wrap

        effective_alpha, _ = await create_or_get_alpha(
            db,
            user_id=alpha.user_id,
            name=alpha.name,
            tags=[],
            expression=alpha.expression,
            settings=s,
            compile=lambda new_id: compile_and_wrap(alpha.expression, alpha_id=str(new_id)),
        )

    try:
        fresh_code = await ensure_fresh_valid(db, effective_alpha)
    except GateError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error": "alpha_invalid", "diagnostics": e.diagnostics},
        )

    run = await create_simulation(db, simulation_in, effective_alpha.id)
    simulation = to_response_dict(run)
    simulation["alpha_id"] = effective_alpha.id
    simulation["universe"] = simulation_in.universe or (effective_alpha.settings or {}).get("universe", "SP500")
    simulation["start_date"] = simulation_in.start_date
    simulation["end_date"] = simulation_in.end_date
    simulation["settings"] = effective_alpha.settings
    simulation["progress"] = 0

    sim_id_str = str(run.id)
    task = asyncio.create_task(
        _phat_su_kien_sau_response(
            redis, kafka, sim_id_str, simulation, fresh_code, effective_alpha.raw_code,
        )
    )
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)

    return simulation


async def _phat_su_kien_cancel_sau_response(
    kafka,
    sim_id: int,
    redis=None,
) -> None:
    sim_id_str = str(sim_id)
    timeout = min(
        IO_TIMEOUT_SECONDS,
        getattr(kafka_producer_mod, "IO_TIMEOUT_SECONDS", IO_TIMEOUT_SECONDS),
    )

    async def _xac_nhan_hien_dien() -> bool:
        pool = get_pool()
        async with pool.acquire() as conn:
            while True:
                row = await conn.fetchrow(
                    "select id from alpha_runs where id = $1 and status = 'cancelled'", sim_id
                )
                if row is not None:
                    return True
                await asyncio.sleep(0.01)

    try:
        await asyncio.wait_for(_xac_nhan_hien_dien(), timeout=timeout)
    except asyncio.TimeoutError:
        import structlog
        structlog.get_logger().error(
            "simulations.cancel_run_not_found_timeout",
            simulation_id=sim_id,
            timeout=timeout,
        )
        return
    except Exception as e:
        import structlog
        structlog.get_logger().error(
            "simulations.verify_cancel_run_failed",
            simulation_id=sim_id,
            error=str(e),
        )
        return

    try:
        await kafka.publish_simulation_failed(
            simulation_id=sim_id_str,
            error="Cancelled by user",
        )
    except Exception as e:
        import structlog
        structlog.get_logger().error(
            "kafka.publish_cancel_failed",
            simulation_id=sim_id,
            error=str(e),
        )
        try:
            pool = get_pool()
            async with pool.acquire() as c:
                await c.execute(
                    "update alpha_runs set status = 'failed', error_msg = $1, updated_at = now() "
                    "where id = $2",
                    str(e) or "Kafka publish cancel failed",
                    sim_id,
                )
        except Exception as pg_err:
            structlog.get_logger().error(
                "simulations.update_status_failed",
                simulation_id=sim_id,
                error=str(pg_err),
            )
            return

        if redis is not None:
            try:
                await redis.set_job_status(sim_id_str, "failed")
            except Exception as redis_err:
                structlog.get_logger().warning(
                    "redis.set_failed",
                    simulation_id=sim_id,
                    error=str(redis_err),
                )


@router.patch("/{simulation_id}/cancel", response_model=SimulationResponse)
async def cancel_simulation_run(
    simulation_id: int,
    db: asyncpg.Connection = Depends(get_conn),
    kafka: Depends = Depends(get_kafka_producer),
    redis: Depends = Depends(get_redis_state),
    current_user: User = Depends(get_current_user),
) -> dict:
    simulation = await get_simulation(db, simulation_id)
    if not simulation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Simulation not found",
        )

    if simulation.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to cancel this simulation",
        )

    updated_simulation = await cancel_simulation(db, simulation)

    task = asyncio.create_task(
        _phat_su_kien_cancel_sau_response(kafka, simulation_id, redis=redis)
    )
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)

    return to_response_dict(updated_simulation)


@router.get("/{simulation_id}/status")
async def get_simulation_status(
    simulation_id: int,
    redis: Depends = Depends(get_redis_state),
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> dict:
    simulation = await get_simulation(db, simulation_id)
    if not simulation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Simulation not found",
        )

    if simulation.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to view this simulation",
        )

    from app.crud.simulation import to_api_status

    sim_id_str = str(simulation_id)
    status_ = await redis.get_job_status(sim_id_str)
    progress = await redis.get_job_progress(sim_id_str)
    job_data = await redis.get_job_data(sim_id_str)
    db_status = to_api_status(simulation.status)

    return {
        "simulation_id": simulation_id,
        "status": status_ or db_status,
        "progress": progress if progress is not None else simulation.progress,
        "db_status": db_status,
        "created_at": simulation.created_at.isoformat() if simulation.created_at else None,
        "started_at": simulation.started_at.isoformat() if simulation.started_at else None,
        "completed_at": simulation.ended_at.isoformat() if simulation.ended_at else None,
        "job_data": job_data,
    }
