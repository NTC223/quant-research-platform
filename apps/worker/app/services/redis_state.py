import json
from typing import Any, Optional

import redis.asyncio as redis
import structlog

from app.config import get_settings

settings = get_settings()
logger = structlog.get_logger()


class RedisState:
    def __init__(self):
        self._client: Optional[redis.Redis] = None

    async def connect(self) -> None:
        self._client = redis.from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
        )
        await self._client.ping()
        logger.info("redis.connected", url=settings.redis_url)

    async def disconnect(self) -> None:
        if self._client:
            await self._client.close()
            self._client = None
            logger.info("redis.disconnected")

    async def set_job_status(
        self,
        simulation_id: str,
        status: str,
        ttl_seconds: int = 86400,
    ) -> None:
        key = f"job:{simulation_id}:status"
        await self._client.setex(key, ttl_seconds, status)
        logger.debug("redis.job.status", simulation_id=simulation_id, status=status)

    async def get_job_status(self, simulation_id: str) -> Optional[str]:
        key = f"job:{simulation_id}:status"
        return await self._client.get(key)

    async def set_job_progress(
        self,
        simulation_id: str,
        progress: int,
        ttl_seconds: int = 3600,
    ) -> None:
        key = f"job:{simulation_id}:progress"
        await self._client.setex(key, ttl_seconds, str(progress))
        logger.debug("redis.job.progress", simulation_id=simulation_id, progress=progress)

    async def get_job_progress(self, simulation_id: str) -> Optional[int]:
        key = f"job:{simulation_id}:progress"
        value = await self._client.get(key)
        return int(value) if value else None

    async def acquire_lock(
        self,
        simulation_id: str,
        ttl_seconds: int = 3600,
    ) -> bool:
        key = f"lock:simulation:{simulation_id}"
        acquired = await self._client.set(key, settings.worker_id, nx=True, ex=ttl_seconds)
        return bool(acquired)

    async def release_lock(self, simulation_id: str) -> None:
        if not self._client:
            return
        try:
            key = f"lock:simulation:{simulation_id}"
            current = await self._client.get(key)
            if current == settings.worker_id:
                await self._client.delete(key)
                logger.debug("redis.lock.released", simulation_id=simulation_id)
        except Exception as e:
            logger.warning("redis.lock.release_failed", simulation_id=simulation_id, error=str(e))

    async def is_locked(self, lock_id: str) -> bool:
        if not self._client:
            return False
        key = f"lock:simulation:{lock_id}"
        return bool(await self._client.exists(key))
