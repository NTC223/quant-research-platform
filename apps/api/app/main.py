from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.db.pool import SEARCH_PATH, create_pool, get_pool, set_pool
from app.db.preflight import verify_schema
from app.api.v1 import api_router
from app.log import setup_logging
from app.events import (
    get_kafka_producer,
    close_kafka_producer,
    get_redis_state,
    close_redis_state,
)
from app.events.kafka_producer import start_kafka_producer_supervisor

settings = get_settings()
logger = structlog.get_logger()


def kiem_cua_hau_dev(settings, log) -> None:
    if not settings.dev_trust_identity_header:
        return
    if settings.environment != "development":
        raise RuntimeError(
            "DEV_TRUST_IDENTITY_HEADER bật ngoài môi trường development "
            f"(environment={settings.environment!r}). Đây là cửa hậu bỏ qua "
            "xác thực -- từ chối khởi động."
        )
    log.warning(
        "auth.dev_identity_header.enabled",
        environment=settings.environment,
        trusted_cidrs=settings.dev_trust_client_cidrs,
    )


async def _verify_schema_with_retry(conn, *, max_wait: int = 90, interval: int = 2) -> None:
    import asyncio

    import os

    if os.environ.get("API_DB_PREFLIGHT_WAIT", "false").lower() not in ("1", "true", "yes"):
        await verify_schema(conn)
        return

    deadline = max_wait
    last_exc: Exception | None = None
    while deadline > 0:
        try:
            await verify_schema(conn)
            return
        except Exception as exc:
            last_exc = exc
            deadline -= interval
            logger.info(
                "database.schema_wait_retry",
                remaining_seconds=max(deadline, 0),
                error=str(exc),
            )
            await asyncio.sleep(interval)
    assert last_exc is not None
    raise last_exc


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    logger.info("application.starting", environment=settings.environment)

    kiem_cua_hau_dev(settings, logger)

    pool = await create_pool(settings.database_url, SEARCH_PATH)
    set_pool(pool)
    async with pool.acquire() as conn:
        await _verify_schema_with_retry(conn)
    logger.info("database.schema_verified")

    if not settings.pool_dag_only:
        try:
            redis_state = await get_redis_state()
            logger.info("redis.initialized")
        except Exception as e:
            logger.warning("redis.init_failed", error=str(e))

        try:
            kafka_producer = await get_kafka_producer()
            await kafka_producer.start()
            logger.info("kafka.producer.initialized")
        except Exception as e:
            logger.warning("kafka.init_failed", error=str(e))
        start_kafka_producer_supervisor()

    logger.info("application.started", port=settings.port)

    yield

    logger.info("application.shutdown")

    try:
        await close_kafka_producer()
        logger.info("kafka.producer.closed")
    except Exception as e:
        logger.warning("kafka.close_failed", error=str(e))

    try:
        await close_redis_state()
        logger.info("redis.closed")
    except Exception as e:
        logger.warning("redis.close_failed", error=str(e))

    await get_pool().close()
    logger.info("database.closed")


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Alpha Research Platform API - Backend for alpha simulation and backtesting",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api/v1")


@app.get("/")
async def root() -> dict:
    return {
        "name": settings.app_name,
        "version": settings.app_version,
        "docs": "/docs",
    }
