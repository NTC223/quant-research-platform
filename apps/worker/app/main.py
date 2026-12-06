import asyncio
import os
import signal
import sys
from typing import Optional

import structlog

from app.config import settings
from app.consumer import SimulationConsumer
from app.db.pool import SEARCH_PATH, create_pool, get_pool, set_pool
from app.logging import setup_logging

logger = structlog.get_logger()


_LOOPBACK_MARKERS = ("localhost", "127.0.0.1", "[::1]", "::1")


def _is_loopback(value: str) -> bool:
    return any(m in value for m in _LOOPBACK_MARKERS)


def kiem_localhost_fallback(app_env: str) -> None:
    if app_env != "production":
        return
    localhost_fields = []
    if _is_loopback(settings.kafka_bootstrap_servers):
        localhost_fields.append("KAFKA_BOOTSTRAP_SERVERS")
    if _is_loopback(settings.redis_url):
        localhost_fields.append("REDIS_URL")
    if _is_loopback(settings.database_url):
        localhost_fields.append("DATABASE_URL")
    if _is_loopback(settings.aws_endpoint_url):
        localhost_fields.append("AWS_ENDPOINT_URL")
    if localhost_fields:
        logger.critical(
            "config.production_localhost_fallback",
            missing_env_vars=localhost_fields,
            msg=(
                f"Production environment is using localhost defaults. "
                f"Set these env vars before starting: {', '.join(localhost_fields)}"
            ),
        )
        raise ValueError(
            f"Production config error: the following env vars must be set: "
            f"{', '.join(localhost_fields)}"
        )


class Worker:
    def __init__(self):
        self.consumer: Optional[SimulationConsumer] = None
        self._consumer_task: Optional[asyncio.Task] = None
        self.running = False

    async def start(self) -> None:
        setup_logging()

        kiem_localhost_fallback(os.getenv("APP_ENV", "development"))

        logger.info("worker.starting", consumer_group=settings.kafka_consumer_group)

        pool = await create_pool(settings.database_url, SEARCH_PATH)
        set_pool(pool)
        logger.info("database.pool_ready")

        self.consumer = SimulationConsumer()
        await self.consumer.start()

        self.running = True
        logger.info("worker.started")

        self._consumer_task = asyncio.create_task(self.consumer.run())

        try:
            while self.running:
                done, _ = await asyncio.wait({self._consumer_task}, timeout=1.0)
                if self._consumer_task in done:
                    if self._consumer_task.cancelled():
                        logger.info("consumer.task_cancelled")
                        break
                    exc = self._consumer_task.exception()
                    if exc:
                        logger.error("consumer.task_failed", error=str(exc), exc_info=exc)
                        self.running = False
                        raise exc
                    logger.warning("consumer.task_exited")
                    self.running = False
                    break
        except asyncio.CancelledError:
            logger.info("worker.cancelled")

        if self._consumer_task and not self._consumer_task.done():
            self._consumer_task.cancel()
            try:
                await self._consumer_task
            except asyncio.CancelledError:
                pass

    async def stop(self) -> None:
        logger.info("worker.stopping")
        self.running = False

        if self._consumer_task and not self._consumer_task.done():
            self._consumer_task.cancel()
            try:
                await self._consumer_task
            except asyncio.CancelledError:
                pass

        if self.consumer:
            await self.consumer.stop()

        await get_pool().close()

        logger.info("worker.stopped")


async def main() -> None:
    worker = Worker()

    loop = asyncio.get_event_loop()

    def shutdown_handler():
        logger.info("shutdown.signal_received")
        asyncio.create_task(worker.stop())

    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, shutdown_handler)

    try:
        await worker.start()
    except Exception as e:
        logger.error("worker.error", error=str(e))
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
