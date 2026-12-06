import asyncio
import json
from typing import Any

import redis.asyncio as redis
import structlog

from app.core.config import get_settings

settings = get_settings()
logger = structlog.get_logger()

IO_TIMEOUT_SECONDS = 5.0


class RedisState:
    def __init__(self):
        self._client: redis.Redis | None = None

    async def connect(self) -> None:
        if self._client is None:
            self._client = redis.from_url(
                settings.redis_url,
                encoding="utf-8",
                decode_responses=True,
            )
            await asyncio.wait_for(self._client.ping(), timeout=IO_TIMEOUT_SECONDS)
            logger.info("redis.connected", url=settings.redis_url)

    async def disconnect(self) -> None:
        if self._client:
            await asyncio.wait_for(self._client.close(), timeout=IO_TIMEOUT_SECONDS)
            self._client = None
            logger.info("redis.disconnected")

    @property
    def client(self) -> redis.Redis:
        if self._client is None:
            raise RuntimeError("Redis not connected")
        return self._client


    async def set_job_status(
        self,
        simulation_id: str,
        status: str,
        ttl_seconds: int = 86400,
    ) -> None:
        key = f"job:{simulation_id}:status"
        await asyncio.wait_for(
            self.client.setex(key, ttl_seconds, status),
            timeout=IO_TIMEOUT_SECONDS,
        )
        logger.debug("redis.job.status.set", simulation_id=simulation_id, status=status)

    async def get_job_status(self, simulation_id: str) -> str | None:
        key = f"job:{simulation_id}:status"
        return await asyncio.wait_for(self.client.get(key), timeout=IO_TIMEOUT_SECONDS)

    async def set_job_progress(
        self,
        simulation_id: str,
        progress: int,
        ttl_seconds: int = 3600,
    ) -> None:
        key = f"job:{simulation_id}:progress"
        await asyncio.wait_for(
            self.client.setex(key, ttl_seconds, str(progress)),
            timeout=IO_TIMEOUT_SECONDS,
        )
        logger.debug("redis.job.progress.set", simulation_id=simulation_id, progress=progress)

    async def get_job_progress(self, simulation_id: str) -> int | None:
        key = f"job:{simulation_id}:progress"
        value = await asyncio.wait_for(self.client.get(key), timeout=IO_TIMEOUT_SECONDS)
        return int(value) if value else None

    async def set_job_data(
        self,
        simulation_id: str,
        data: dict[str, Any],
        ttl_seconds: int = 86400,
    ) -> None:
        key = f"job:{simulation_id}:data"
        await asyncio.wait_for(
            self.client.setex(key, ttl_seconds, json.dumps(data)),
            timeout=IO_TIMEOUT_SECONDS,
        )
        logger.debug("redis.job.data.set", simulation_id=simulation_id)

    async def get_job_data(self, simulation_id: str) -> dict[str, Any] | None:
        key = f"job:{simulation_id}:data"
        value = await asyncio.wait_for(self.client.get(key), timeout=IO_TIMEOUT_SECONDS)
        return json.loads(value) if value else None


    async def acquire_lock(
        self,
        resource: str,
        owner: str,
        ttl_seconds: int = 1800,
    ) -> bool:
        key = f"lock:{resource}"
        acquired = await asyncio.wait_for(
            self.client.set(key, owner, nx=True, ex=ttl_seconds),
            timeout=IO_TIMEOUT_SECONDS,
        )
        if acquired:
            logger.debug("redis.lock.acquired", resource=resource, owner=owner)
        return bool(acquired)

    async def release_lock(self, resource: str, owner: str) -> bool:
        key = f"lock:{resource}"
        current_owner = await asyncio.wait_for(self.client.get(key), timeout=IO_TIMEOUT_SECONDS)
        if current_owner == owner:
            await asyncio.wait_for(self.client.delete(key), timeout=IO_TIMEOUT_SECONDS)
            logger.debug("redis.lock.released", resource=resource, owner=owner)
            return True
        return False

    async def renew_lock(self, resource: str, owner: str, ttl_seconds: int = 1800) -> bool:
        key = f"lock:{resource}"
        current_owner = await asyncio.wait_for(self.client.get(key), timeout=IO_TIMEOUT_SECONDS)
        if current_owner == owner:
            await asyncio.wait_for(self.client.expire(key, ttl_seconds), timeout=IO_TIMEOUT_SECONDS)
            return True
        return False


    async def check_rate_limit(
        self,
        user_id: str,
        endpoint: str,
        max_requests: int = 100,
        window_seconds: int = 60,
    ) -> tuple[bool, int]:
        key = f"ratelimit:user:{user_id}:{endpoint}"

        pipe = self.client.pipeline()
        pipe.incr(key)
        pipe.expire(key, window_seconds)
        results = await asyncio.wait_for(pipe.execute(), timeout=IO_TIMEOUT_SECONDS)

        current_count = results[0]
        remaining = max(0, max_requests - current_count)

        return current_count <= max_requests, remaining


    async def set_session(
        self,
        session_id: str,
        data: dict[str, Any],
        ttl_seconds: int = 86400,
    ) -> None:
        key = f"session:{session_id}"
        await asyncio.wait_for(
            self.client.setex(key, ttl_seconds, json.dumps(data)),
            timeout=IO_TIMEOUT_SECONDS,
        )

    async def get_session(self, session_id: str) -> dict[str, Any] | None:
        key = f"session:{session_id}"
        value = await asyncio.wait_for(self.client.get(key), timeout=IO_TIMEOUT_SECONDS)
        return json.loads(value) if value else None

    async def delete_session(self, session_id: str) -> None:
        key = f"session:{session_id}"
        await asyncio.wait_for(self.client.delete(key), timeout=IO_TIMEOUT_SECONDS)


    async def set_user_presence(
        self,
        user_id: str,
        endpoint: str,
        ttl_seconds: int = 300,
    ) -> None:
        key = f"presence:user:{user_id}"
        data = json.dumps({"endpoint": endpoint, "connected_at": "now()"})
        await asyncio.wait_for(
            self.client.setex(key, ttl_seconds, data),
            timeout=IO_TIMEOUT_SECONDS,
        )

    async def get_user_presence(self, user_id: str) -> dict[str, Any] | None:
        key = f"presence:user:{user_id}"
        value = await asyncio.wait_for(self.client.get(key), timeout=IO_TIMEOUT_SECONDS)
        return json.loads(value) if value else None


    async def cleanup_job(self, simulation_id: str) -> None:
        keys = [
            f"job:{simulation_id}:status",
            f"job:{simulation_id}:progress",
            f"job:{simulation_id}:data",
        ]
        await asyncio.wait_for(self.client.delete(*keys), timeout=IO_TIMEOUT_SECONDS)
        logger.debug("redis.job.cleanup", simulation_id=simulation_id)


_redis_state: RedisState | None = None


async def get_redis_state() -> RedisState:
    global _redis_state
    if _redis_state is None:
        _redis_state = RedisState()
        await _redis_state.connect()
    return _redis_state


async def close_redis_state() -> None:
    global _redis_state
    if _redis_state:
        await _redis_state.disconnect()
        _redis_state = None
