import asyncio
import json
import time
from datetime import datetime, timezone
from typing import Any

import structlog
from aiokafka import AIOKafkaProducer

from app.core.config import get_settings

settings = get_settings()
logger = structlog.get_logger()

IO_TIMEOUT_SECONDS = 5.0

RETRY_BACKOFF_SECONDS = 5.0


def _kafka_sasl_kwargs() -> dict:
    if not settings.kafka_security_protocol:
        return {}
    missing = []
    if not settings.kafka_sasl_username:
        missing.append("API_KAFKA_SASL_USERNAME")
    if not settings.kafka_sasl_password:
        missing.append("API_KAFKA_SASL_PASSWORD")
    if missing:
        raise RuntimeError(
            f"API_KAFKA_SECURITY_PROTOCOL is set ({settings.kafka_security_protocol}) but "
            f"required credentials missing: {', '.join(missing)}. "
            "Strimzi user secret `alpha-api-user` must be synced into api-secret."
        )
    return {
        "security_protocol": settings.kafka_security_protocol,
        "sasl_mechanism": settings.kafka_sasl_mechanism,
        "sasl_plain_username": settings.kafka_sasl_username,
        "sasl_plain_password": settings.kafka_sasl_password,
    }


class KafkaProducer:
    def __init__(self):
        self._producer: AIOKafkaProducer | None = None
        self._lock: asyncio.Lock | None = None
        self._last_failure_time: float = 0.0
        self._last_error: BaseException | None = None

    def _get_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    def is_ready(self) -> bool:
        return self._producer is not None

    async def start(self) -> None:
        async with self._get_lock():
            if self.is_ready():
                return

            now = time.monotonic()
            if self._last_failure_time > 0 and (now - self._last_failure_time) < RETRY_BACKOFF_SECONDS:
                raise RuntimeError(
                    f"Kafka producer unavailable (cooldown active: {round(RETRY_BACKOFF_SECONDS - (now - self._last_failure_time), 1)}s remaining, last error: {self._last_error})"
                )

            self._producer = AIOKafkaProducer(
                bootstrap_servers=settings.kafka_bootstrap_servers,
                client_id=settings.kafka_client_id,
                value_serializer=lambda v: json.dumps(v, default=str).encode("utf-8"),
                key_serializer=lambda k: k.encode("utf-8") if k else None,
                acks="all",
                enable_idempotence=True,
                **_kafka_sasl_kwargs(),
            )
            try:
                await asyncio.wait_for(self._producer.start(), timeout=IO_TIMEOUT_SECONDS)
                self._last_failure_time = 0.0
                self._last_error = None
                logger.info("kafka.producer.started", servers=settings.kafka_bootstrap_servers)
            except BaseException as e:
                self._producer = None
                self._last_failure_time = time.monotonic()
                self._last_error = e
                raise

    async def stop(self) -> None:
        if self._producer:
            try:
                await asyncio.wait_for(self._producer.stop(), timeout=IO_TIMEOUT_SECONDS)
                logger.info("kafka.producer.stopped")
            except (asyncio.TimeoutError, TimeoutError) as e:
                logger.warning("kafka.producer.stop_timeout", error=str(e))
            finally:
                self._producer = None
                self._last_failure_time = 0.0
                self._last_error = None

    async def publish(
        self,
        topic: str,
        key: str | None,
        value: dict[str, Any],
    ) -> None:
        if not self.is_ready():
            raise RuntimeError("Kafka producer not ready")

        if self._producer is None:
            raise RuntimeError("Kafka producer not started")

        try:
            await asyncio.wait_for(
                self._producer.send_and_wait(topic, value=value, key=key),
                timeout=IO_TIMEOUT_SECONDS,
            )
            logger.debug(
                "kafka.message.published",
                topic=topic,
                key=key,
                event_type=value.get("event_type"),
            )
        except Exception as e:
            logger.error(
                "kafka.message.publish_failed",
                topic=topic,
                key=key,
                error=str(e),
            )
            raise

    async def publish_simulation_created(self, simulation_id: str, data: dict[str, Any]) -> None:
        event = {
            "event_type": "simulation.created",
            "simulation_id": simulation_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": data,
        }
        await self.publish(
            topic=settings.kafka_topic_jobs_created,
            key=simulation_id,
            value=event,
        )

    async def publish_submission_job(self, job_id: str, data: dict[str, Any]) -> None:
        event = {
            "event_type": "submission.created",
            "job_id": job_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": data,
        }
        await self.publish(
            topic=settings.kafka_topic_submission_jobs,
            key=job_id,
            value=event,
        )

    async def publish_self_correlation_requested(
        self, run_id: int, alpha_id: int, commit: bool = False, request_id: str = "",
        requested_by: int = 0, candidate: dict[str, Any] | None = None,
    ) -> None:
        event = {
            "event_type": "self_correlation.requested",
            "run_id": run_id,
            "alpha_id": alpha_id,
            "commit": commit,
            "request_id": request_id,
            "requested_by": requested_by,
            "candidate": candidate or {},
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        await self.publish(
            topic=settings.kafka_topic_self_correlation_jobs,
            key=str(run_id),
            value=event,
        )

    async def publish_simulation_progress(
        self,
        simulation_id: str,
        progress: int,
        stage: str,
    ) -> None:
        event = {
            "event_type": "simulation.progress",
            "simulation_id": simulation_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "progress": progress,
            "stage": stage,
        }
        await self.publish(
            topic=settings.kafka_topic_jobs_progress,
            key=simulation_id,
            value=event,
        )

    async def publish_simulation_completed(
        self,
        simulation_id: str,
        results: dict[str, Any],
    ) -> None:
        event = {
            "event_type": "simulation.completed",
            "simulation_id": simulation_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "results": results,
        }
        await self.publish(
            topic=settings.kafka_topic_jobs_completed,
            key=simulation_id,
            value=event,
        )

    async def publish_simulation_failed(
        self,
        simulation_id: str,
        error: str,
    ) -> None:
        event = {
            "event_type": "simulation.failed",
            "simulation_id": simulation_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "error": error,
        }
        await self.publish(
            topic=settings.kafka_topic_jobs_failed,
            key=simulation_id,
            value=event,
        )


_kafka_producer: KafkaProducer | None = None
_supervisor_task: asyncio.Task | None = None
_background_tasks: set[asyncio.Task] = set()


async def _supervisor_loop() -> None:
    while True:
        try:
            producer = await get_kafka_producer()
            if not producer.is_ready():
                try:
                    await producer.start()
                    logger.info("kafka.producer.recovered")
                except Exception as e:
                    logger.warning("kafka.producer.recover_failed", error=str(e))
            await asyncio.sleep(RETRY_BACKOFF_SECONDS)
        except asyncio.CancelledError:
            break
        except BaseException as e:
            logger.error("kafka.producer.supervisor_error", error=str(e))
            await asyncio.sleep(RETRY_BACKOFF_SECONDS)


def start_kafka_producer_supervisor() -> asyncio.Task | None:
    global _supervisor_task
    if _supervisor_task is not None and not _supervisor_task.done():
        return _supervisor_task

    task = asyncio.create_task(_supervisor_loop(), name="kafka-producer-supervisor")
    _supervisor_task = task
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


start_kafka_supervisor = start_kafka_producer_supervisor


async def stop_kafka_producer_supervisor() -> None:
    global _supervisor_task
    if _supervisor_task is not None:
        task = _supervisor_task
        _supervisor_task = None
        if not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass


async def get_kafka_producer() -> KafkaProducer:
    global _kafka_producer
    if _kafka_producer is None:
        _kafka_producer = KafkaProducer()
    return _kafka_producer


async def close_kafka_producer() -> None:
    global _kafka_producer
    await stop_kafka_producer_supervisor()
    if _kafka_producer:
        await _kafka_producer.stop()
        _kafka_producer = None
