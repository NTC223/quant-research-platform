import asyncio
import datetime as dt
import json
from typing import Optional

import structlog
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer, TopicPartition
from aiokafka.errors import KafkaError

from app.config_k8s import get_settings
from app.db.health import outcome_for, record_health_safely
from app.db.pnl import load_pnl_series, load_self_correlation_pool
from app.db.pool import get_conn
from app.db.writer import claim_run, fail_active_run
from app.services.backtest import BacktestService
from app.services.correlation import DEFAULT_MIN_OVERLAP_DAYS, evaluate_self_correlation, self_corr_window
from app.services.is_gate import build_self_correlation_check
from app.services.reconcile import fail_stale_runs, republish_stuck
from app.services.redis_state import RedisState
from app.services.resource_meter import UsageMeter
from app.services.submission import run_submission
from app.services.universe_registry import get_universe

settings = get_settings()
logger = structlog.get_logger()


def _kafka_sasl_kwargs() -> dict:
    if not settings.kafka_security_protocol:
        return {}
    if not (settings.kafka_sasl_username and settings.kafka_sasl_password):
        raise RuntimeError(
            "KAFKA_SECURITY_PROTOCOL is set but KAFKA_SASL_USERNAME and/or "
            "KAFKA_SASL_PASSWORD is empty. Strimzi user secret `alpha-worker-user` "
            "must be synced into worker-secret (see k8s/charts/platform/templates/worker)."
        )
    return {
        "security_protocol": settings.kafka_security_protocol,
        "sasl_mechanism": settings.kafka_sasl_mechanism,
        "sasl_plain_username": settings.kafka_sasl_username,
        "sasl_plain_password": settings.kafka_sasl_password,
    }


class SimulationConsumer:
    def __init__(self):
        self._consumer: Optional[AIOKafkaConsumer] = None
        self._producer: Optional[AIOKafkaProducer] = None
        self._redis: Optional[RedisState] = None
        self._backtest_service: Optional[BacktestService] = None
        self._running = False
        self._reconcile_task: Optional[asyncio.Task] = None
        self._inflight_message = None
        self._inflight_event: Optional[dict] = None

    async def start(self) -> None:
        self._redis = RedisState()
        await self._redis.connect()
        logger.info("redis.connected")

        self._backtest_service = BacktestService()
        logger.info("backtest_service.initialized")

        sasl = _kafka_sasl_kwargs()

        self._consumer = AIOKafkaConsumer(
            settings.kafka_topic_jobs_created,
            settings.kafka_topic_submission_jobs,
            settings.kafka_topic_self_correlation_jobs,
            bootstrap_servers=settings.kafka_bootstrap_servers,
            group_id=settings.kafka_consumer_group,
            auto_offset_reset="earliest",
            enable_auto_commit=True,
            auto_commit_interval_ms=5000,
            max_poll_interval_ms=settings.kafka_max_poll_interval_ms,
            **sasl,
        )
        await self._consumer.start()
        logger.info(
            "kafka.consumer.started",
            topics=[
                settings.kafka_topic_jobs_created,
                settings.kafka_topic_submission_jobs,
                settings.kafka_topic_self_correlation_jobs,
            ],
            group_id=settings.kafka_consumer_group,
            security_protocol=settings.kafka_security_protocol or "PLAINTEXT",
        )

        self._producer = AIOKafkaProducer(
            bootstrap_servers=settings.kafka_bootstrap_servers,
            value_serializer=lambda v: json.dumps(v, default=str).encode("utf-8"),
            key_serializer=lambda k: k.encode("utf-8") if isinstance(k, str) else k,
            **sasl,
        )
        await self._producer.start()
        logger.info("kafka.producer.started")

        stale_threshold = dt.timedelta(seconds=settings.simulation_timeout_seconds + 600)
        try:
            async with get_conn() as conn:
                failed_runs = await fail_stale_runs(
                    conn,
                    self._redis,
                    older_than=stale_threshold,
                )
                if failed_runs:
                    logger.info("reconcile.startup_stale_runs_failed", count=len(failed_runs), run_ids=failed_runs)
        except Exception as e:
            logger.error("reconcile.fail_stale_runs_startup_failed", error=str(e))

        try:
            async with get_conn() as conn:
                count = await republish_stuck(
                    conn,
                    self._producer,
                    self._redis,
                    topic=settings.kafka_topic_submission_jobs,
                )
                logger.info("reconcile.startup_complete", count=count)
        except Exception as e:
            logger.error("reconcile.startup_failed", error=str(e))

        self._running = True
        self._reconcile_task = asyncio.create_task(self._reconcile_loop())

    async def stop(self) -> None:
        self._running = False

        try:
            from app.services.submission import cancel_delayed_republishes
            cancel_delayed_republishes()
        except Exception:
            pass

        if self._reconcile_task:
            self._reconcile_task.cancel()
            try:
                await self._reconcile_task
            except asyncio.CancelledError:
                pass
            self._reconcile_task = None

        if self._producer:
            await self._producer.stop()
            logger.info("kafka.producer.stopped")

        if self._consumer:
            await self._consumer.stop()
            logger.info("kafka.consumer.stopped")

        if self._redis:
            await self._redis.disconnect()
            logger.info("redis.disconnected")

    async def _reconcile_loop(self) -> None:
        logger.info("reconcile.periodic_loop_started")
        while self._running:
            try:
                await asyncio.sleep(15 * 60)
                if not self._running:
                    break

                stale_threshold = dt.timedelta(seconds=settings.simulation_timeout_seconds + 600)
                try:
                    async with get_conn() as conn:
                        failed_runs = await fail_stale_runs(
                            conn,
                            self._redis,
                            older_than=stale_threshold,
                        )
                        if failed_runs:
                            logger.info("reconcile.periodic_stale_runs_failed", count=len(failed_runs), run_ids=failed_runs)
                except Exception as e:
                    logger.error("reconcile.periodic_fail_stale_runs_failed", error=str(e))

                async with get_conn() as conn:
                    count = await republish_stuck(
                        conn,
                        self._producer,
                        self._redis,
                        topic=settings.kafka_topic_submission_jobs,
                    )
                    logger.info("reconcile.periodic_complete", count=count)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("reconcile.periodic_failed", error=str(e))

    async def run(self) -> None:
        self._running = True
        logger.info("consumer.loop.started")

        try:
            async for message in self._consumer:
                if not self._running:
                    break

                try:
                    raw_val = message.value
                    if isinstance(raw_val, (bytes, bytearray)):
                        event = json.loads(raw_val.decode("utf-8"))
                    elif isinstance(raw_val, str):
                        event = json.loads(raw_val)
                    elif isinstance(raw_val, dict):
                        event = raw_val
                    else:
                        raise ValueError(f"Unsupported message value type: {type(raw_val)}")

                    if not isinstance(event, dict):
                        raise ValueError(f"Expected JSON object, got {type(event).__name__}")
                except Exception as e:
                    logger.error(
                        "consumer.deserialization_error",
                        topic=message.topic,
                        partition=message.partition,
                        offset=message.offset,
                        error=str(e),
                    )
                    tp = TopicPartition(message.topic, message.partition)
                    if hasattr(self._consumer, "commit"):
                        await self._consumer.commit({tp: message.offset + 1})
                    continue

                task = asyncio.create_task(self._process_message(message, event))
                self._inflight_message = message
                self._inflight_event = event
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    await self._drain_inflight(task, settings.worker_drain_seconds)
                    raise
                except Exception as e:
                    logger.error(
                        "consumer.message_error",
                        topic=message.topic,
                        partition=message.partition,
                        offset=message.offset,
                        error=str(e),
                    )

        except KafkaError as e:
            logger.error("consumer.kafka_error", error=str(e))
            raise

    async def _drain_inflight(self, task: asyncio.Task, timeout: float) -> bool:
        loop = asyncio.get_running_loop()
        started = loop.time()
        deadline = started + timeout
        message = self._inflight_message
        event = self._inflight_event
        log_fields = {
            "topic": getattr(message, "topic", None),
            "partition": getattr(message, "partition", None),
            "offset": getattr(message, "offset", None),
            "simulation_id": event.get("simulation_id") if isinstance(event, dict) else None,
        }
        logger.info("consumer.drain_started", waited_seconds=0.0, timeout_seconds=timeout, **log_fields)

        while not task.done():
            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            try:
                await asyncio.wait({task}, timeout=remaining)
            except asyncio.CancelledError:
                continue

        if not task.done():
            task.cancel()
            while not task.done():
                try:
                    await asyncio.wait({task})
                except asyncio.CancelledError:
                    continue
            logger.warning(
                "consumer.drain_timeout",
                waited_seconds=round(loop.time() - started, 3),
                **log_fields,
            )
            return False

        if not task.cancelled() and task.exception() is not None:
            logger.error("consumer.message_error", error=str(task.exception()), **log_fields)
        logger.info(
            "consumer.drain_done",
            waited_seconds=round(loop.time() - started, 3),
            **log_fields,
        )
        return True

    async def _process_message(self, message, event: Optional[dict] = None) -> None:
        if event is None:
            event = message.value
            if isinstance(event, (bytes, bytearray)):
                event = json.loads(event.decode("utf-8"))
        event_type = event.get("event_type") if isinstance(event, dict) else None
        simulation_id = event.get("simulation_id") if isinstance(event, dict) else None

        logger.info(
            "consumer.processing",
            event_type=event_type,
            simulation_id=simulation_id,
            partition=message.partition,
            offset=message.offset,
        )

        if event_type == "simulation.created":
            await self._handle_simulation_created(event)
        elif event_type == "submission.created":
            await self._handle_submission(event)
        elif event_type == "self_correlation.requested":
            await self._handle_self_correlation(event)
        else:
            logger.warning("consumer.unknown_event", event_type=event_type)

    async def _handle_simulation_created(self, event: dict) -> None:
        simulation_id = event["simulation_id"]
        run_id = int(simulation_id)
        data = event.get("data", {})

        logger.info("simulation.processing", simulation_id=simulation_id)

        try:
            if not await self._redis.acquire_lock(simulation_id):
                logger.warning("simulation.already_locked", simulation_id=simulation_id)
                return

            meter: Optional[UsageMeter] = None
            try:
                async with get_conn() as conn:
                    claimed = await claim_run(conn, run_id)
                if not claimed:
                    logger.warning("simulation.redelivered_finished_run", simulation_id=simulation_id)
                    return

                meter = UsageMeter()

                await self._redis.set_job_status(simulation_id, "running")
                await self._redis.set_job_progress(simulation_id, 0)

                async def update_progress(progress: int, stage: str):
                    await self._redis.set_job_progress(simulation_id, progress)

                    await self._producer.send_and_wait(
                        settings.kafka_topic_jobs_progress,
                        key=simulation_id,
                        value={
                            "event_type": "simulation.progress",
                            "simulation_id": simulation_id,
                            "progress": progress,
                            "stage": stage,
                            "worker_id": settings.worker_id,
                        },
                    )

                results = await self._backtest_service.execute(
                    simulation_id=simulation_id,
                    artifact=data.get("artifact"),
                    settings=data.get("settings", {}),
                    progress_callback=update_progress,
                    meter=meter,
                )


                await self._redis.set_job_status(simulation_id, "completed")
                await self._redis.set_job_progress(simulation_id, 100)

                await self._producer.send_and_wait(
                    settings.kafka_topic_jobs_completed,
                    key=simulation_id,
                    value={
                        "event_type": "simulation.completed",
                        "simulation_id": simulation_id,
                        "results": results,
                        "worker_id": settings.worker_id,
                    },
                )

                logger.info(
                    "simulation.completed",
                    simulation_id=simulation_id,
                    sharpe=results.get("sharpe"),
                )

                await record_health_safely(run_id, meter.total, outcome_for(None))

            except asyncio.CancelledError as e:
                await self._mark_run_failed(
                    simulation_id, run_id, "Worker dừng giữa job. Hãy simulate lại."
                )
                if meter is not None:
                    await record_health_safely(run_id, meter.total, outcome_for(e))
                raise
            except Exception as e:
                logger.error(
                    "simulation.failed",
                    simulation_id=simulation_id,
                    error=str(e),
                )
                await self._mark_run_failed(simulation_id, run_id, str(e))
                if meter is not None:
                    await record_health_safely(run_id, meter.total, outcome_for(e))
            finally:
                await self._redis.release_lock(simulation_id)

        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error("simulation.unhandled_error", simulation_id=simulation_id, error=str(e))

    async def _mark_run_failed(self, simulation_id: str, run_id: int, message: str) -> None:
        updated = True
        try:
            async with get_conn() as conn:
                updated = await fail_active_run(conn, run_id, message)
            if not updated:
                logger.info(
                    "simulation.mark_failed_skipped_inactive_run",
                    simulation_id=simulation_id,
                    run_id=run_id,
                )
        except Exception as e:
            logger.error(
                "simulation.failed_db_error",
                simulation_id=simulation_id,
                run_id=run_id,
                error=str(e),
            )

        if updated:
            try:
                if self._redis:
                    await self._redis.set_job_status(simulation_id, "failed")
            except Exception as e:
                logger.warning(
                    "simulation.failed_redis_error",
                    simulation_id=simulation_id,
                    error=str(e),
                )

            try:
                if hasattr(self, "_producer") and self._producer:
                    await self._producer.send_and_wait(
                        settings.kafka_topic_jobs_completed,
                        key=simulation_id,
                        value={
                            "event_type": "simulation.failed",
                            "simulation_id": simulation_id,
                            "error": message,
                            "worker_id": settings.worker_id,
                        },
                    )
            except Exception as e:
                logger.warning(
                    "simulation.failed_kafka_error",
                    simulation_id=simulation_id,
                    error=str(e),
                )

        try:
            if self._redis:
                await self._redis.release_lock(simulation_id)
        except Exception as e:
            logger.warning(
                "simulation.failed_lock_error",
                simulation_id=simulation_id,
                error=str(e),
            )

    async def _handle_submission(self, event: dict) -> None:
        data = event.get("data", {})
        alpha_id = data.get("alpha_id")
        if alpha_id is None:
            logger.error("submission.missing_alpha_id", event=event)
            return

        job_id = data.get("job_id") or event.get("job_id")
        lock_id = f"submission-{alpha_id}"
        if not await self._redis.acquire_lock(lock_id):
            logger.warning("submission.already_locked", lock_id=lock_id, alpha_id=alpha_id)
            return

        try:
            job_payload = {
                "alpha_id": alpha_id,
                "job_id": job_id,
                "producer": self._producer if hasattr(self, "_producer") else None,
                "topic": settings.kafka_topic_submission_jobs,
            }
            async with get_conn() as conn:
                result = await run_submission(conn, self._backtest_service, job_payload)

            if hasattr(self, "_producer") and self._producer is not None:
                if result.get("decision") != "deferred":
                    await self._producer.send_and_wait(
                        settings.kafka_topic_submission_done,
                        key=str(job_id) if job_id else str(alpha_id),
                        value={
                            "event_type": "submission.done",
                            "job_id": job_id,
                            "alpha_id": alpha_id,
                            **result,
                        },
                    )
        except Exception as exc:
            logger.error(
                "submission.processing_failed",
                alpha_id=alpha_id,
                job_id=job_id,
                error=str(exc),
            )
        finally:
            await self._redis.release_lock(lock_id)

    async def _handle_self_correlation(self, event: dict) -> None:
        run_id = event["run_id"]
        alpha_id = event["alpha_id"]
        commit = event["commit"]
        request_id = event["request_id"]
        candidate = event["candidate"]

        request_id_col = "self_correlation_request_id"
        error_col = "self_correlation_error"

        try:
            universe = get_universe(candidate["universe"])
            if candidate.get("anchor_date") is None:
                raise ValueError("candidate.anchor_date is required for self-correlation but was null")
            anchor_date = dt.date.fromisoformat(candidate["anchor_date"])
            window = self_corr_window(anchor_date, universe.corr_window_years)
            thresholds = {
                "corr_threshold": universe.corr_threshold,
                "corr_sharpe_margin": universe.corr_sharpe_margin,
                "min_overlap_days": DEFAULT_MIN_OVERLAP_DAYS,
            }

            async with get_conn() as conn:
                candidate_pnl = await load_pnl_series(conn, alpha_id, window, run_ids=[run_id])

                if candidate_pnl.is_empty() or candidate_pnl.height < DEFAULT_MIN_OVERLAP_DAYS:
                    check = {
                        "name": "Self-correlation", "status": "PENDING", "value": None,
                        "cutoff": thresholds["corr_threshold"],
                        "message": (
                            "Self-correlation check skipped: not enough PnL history "
                            f"(need >= {DEFAULT_MIN_OVERLAP_DAYS} trading days)."
                        ),
                    }
                    await self._write_self_correlation(
                        conn, run_id=run_id, commit=commit, request_id=request_id,
                        max_corr=None, min_corr=None, against_alpha_id=None,
                        correlated_alphas=[], passed=None, error=None,
                        check=check, is_gate_pass=None,
                    )
                    return

                pool_rows = await load_self_correlation_pool(
                    conn, user_id=event["requested_by"], exclude_alpha_id=alpha_id, window=window,
                )
                pool = [(r["alpha_id"], r["pnl"], r["sharpe"]) for r in pool_rows]
                pool_by_id = {r["alpha_id"]: r for r in pool_rows}

                result = evaluate_self_correlation(
                    candidate_pnl, candidate["sharpe"], pool, window, thresholds,
                )
                check = build_self_correlation_check(
                    result, thresholds["corr_threshold"], thresholds["corr_sharpe_margin"],
                )
                correlated_alphas = []
                for vid, rho in sorted(result.correlated, key=lambda t: -t[1])[:5]:
                    row = pool_by_id[vid]
                    correlated_alphas.append({
                        "alpha_id": vid, "alpha_name": row["alpha_name"], "universe": row["universe"],
                        "rho": rho, "sharpe": row["sharpe"], "returns": row["returns"],
                        "turnover": row["turnover"], "fitness": row["fitness"], "margin": row["margin"],
                    })

                await self._write_self_correlation(
                    conn, run_id=run_id, commit=commit, request_id=request_id,
                    max_corr=result.max_corr, min_corr=result.min_corr,
                    against_alpha_id=result.against_alpha_id, correlated_alphas=correlated_alphas,
                    passed=result.passed, error=None, check=check,
                    is_gate_pass=None,
                )
        except Exception as e:
            logger.error("self_correlation.failed", run_id=run_id, error=str(e))
            check = build_self_correlation_check(None, 0.70, 1.1, error=str(e))
            async with get_conn() as conn:
                await self._write_self_correlation(
                    conn, run_id=run_id, commit=commit, request_id=request_id,
                    max_corr=None, min_corr=None, against_alpha_id=None, correlated_alphas=None,
                    passed=None, error=str(e), check=check if commit else None, is_gate_pass=None,
                )

    async def _write_self_correlation(
        self, conn, *, run_id, commit, request_id, max_corr, min_corr, against_alpha_id,
        correlated_alphas, passed, error, check, is_gate_pass,
    ) -> None:
        async with conn.transaction():
            from app.db import self_correlation as self_corr_repo

            row = await conn.fetchrow(
                "select is_gate from research.run_result where run_id = $1 for update", run_id,
            )
            is_gate = list(row.get("is_gate") or []) if row else []

            await self_corr_repo.record(
                conn,
                run_id=run_id,
                request_id=request_id,
                max_corr=max_corr,
                min_corr=min_corr,
                against_alpha_id=against_alpha_id,
                correlated_alphas=correlated_alphas,
                passed=passed,
                error=error,
            )

            if commit and check is not None:
                is_gate_moi = [c for c in is_gate if c.get("name") != "Self-correlation"] + [check]
                await conn.execute(
                    "update research.run_result set is_gate = $2 where run_id = $1",
                    run_id,
                    is_gate_moi,
                )
