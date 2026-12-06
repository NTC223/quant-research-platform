import asyncio
import errno
import os
from pathlib import Path
import signal
import threading
from unittest import mock
import polars as pl
import pytest

from app.consumer import SimulationConsumer
from app.services.backtest import BacktestService, FingerprintMismatchError
from app.services.isolated import (
    SimulationOutOfMemoryError,
    SimulationTimeoutError,
    run_isolated,
    run_window_isolated,
)
from app.services.resource_meter import UsageMeter
from alpha_dsl import compile_alpha, load_catalog_dir


def _killed():
    os.kill(os.getpid(), signal.SIGKILL)


def _boom():
    raise ValueError("lỗi thường")


def _mismatch():
    raise FingerprintMismatchError("Version mismatch in child process")


def _ok(x):
    return x * 2


def _make_df():
    return pl.DataFrame({"a": [1, 2, 3], "b": ["x", "y", "z"]})


def _slow_target(seconds: float = 10.0) -> str:
    import time
    time.sleep(seconds)
    return "completed"


def _add_numbers(a: int, b: int) -> int:
    return a + b


def _alloc_and_return(mb: int) -> str:
    buf = bytearray(mb * 1024 * 1024)
    for i in range(0, len(buf), 4096):
        buf[i] = 1
    return "ok"


def _alloc_and_die(mb: int) -> None:
    import time
    buf = bytearray(mb * 1024 * 1024)
    for i in range(0, len(buf), 4096):
        buf[i] = 1
    time.sleep(0.6)
    os.kill(os.getpid(), signal.SIGKILL)


def test_child_killed_maps_to_out_of_memory():
    with pytest.raises(SimulationOutOfMemoryError, match="vượt bộ nhớ"):
        run_isolated(_killed)


def test_regular_exception_passes_through():
    with pytest.raises(ValueError, match="lỗi thường"):
        run_isolated(_boom)


def test_custom_exception_type_preserved():
    with pytest.raises(FingerprintMismatchError, match="Version mismatch in child process"):
        run_isolated(_mismatch)


def test_worker_still_works_after_a_killed_child():
    with pytest.raises(SimulationOutOfMemoryError):
        run_isolated(_killed)
    assert run_isolated(_ok, 21) == 42


def test_dataframe_result_passes_through_spawn():
    df = run_isolated(_make_df)
    assert isinstance(df, pl.DataFrame)
    assert df["a"].to_list() == [1, 2, 3]


def test_run_isolated_timeout_kills_child():
    proc_holder = []
    with pytest.raises(TimeoutError):
        run_isolated(_slow_target, 5.0, timeout=0.1, _proc_holder=proc_holder)
    assert len(proc_holder) == 1
    assert not proc_holder[0].is_alive()


@pytest.mark.asyncio
async def test_run_window_isolated_spawn_real_execution():
    result = await run_window_isolated(_target_fn=_add_numbers, a=20, b=22)
    assert result == 42


@pytest.mark.asyncio
async def test_run_window_isolated_spawn_dataframe():
    df = await run_window_isolated(_target_fn=_make_df)
    assert isinstance(df, pl.DataFrame)
    assert df["a"].to_list() == [1, 2, 3]


@pytest.mark.asyncio
async def test_run_window_isolated_spawn_exception_preserved():
    with pytest.raises(ValueError, match="lỗi thường"):
        await run_window_isolated(_target_fn=_boom)


@pytest.mark.asyncio
async def test_run_window_isolated_spawn_custom_exception_preserved():
    with pytest.raises(FingerprintMismatchError, match="Version mismatch in child process"):
        await run_window_isolated(_target_fn=_mismatch)


@pytest.mark.asyncio
async def test_run_window_isolated_spawn_killed_maps_to_oom():
    with pytest.raises(SimulationOutOfMemoryError, match="vượt bộ nhớ"):
        await run_window_isolated(_target_fn=_killed)


@pytest.mark.asyncio
async def test_run_window_isolated_timeout_kills_child():
    proc_holder = []
    with pytest.raises(TimeoutError):
        await run_window_isolated(
            _target_fn=_slow_target,
            timeout=0.1,
            _proc_holder=proc_holder,
            seconds=5.0,
        )
    assert len(proc_holder) == 1
    proc = proc_holder[0]
    assert not proc.is_alive()


@pytest.mark.asyncio
async def test_run_window_isolated_cancellation_kills_child():
    proc_holder = []
    task = asyncio.create_task(
        run_window_isolated(
            _target_fn=_slow_target,
            _proc_holder=proc_holder,
            seconds=10.0,
        )
    )

    for _ in range(50):
        if proc_holder:
            break
        await asyncio.sleep(0.02)

    assert len(proc_holder) == 1
    proc = proc_holder[0]
    pid = proc.pid
    assert pid is not None
    assert proc.is_alive()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    for _ in range(50):
        if not proc.is_alive():
            break
        await asyncio.sleep(0.02)

    assert not proc.is_alive()

    try:
        os.kill(pid, 0)
        alive = True
    except OSError as err:
        alive = err.errno != errno.ESRCH
    assert not alive


def _valid_run_payload():
    return {
        "simulation_id": "12345",
        "artifact": {
            **compile_alpha(
                "returns",
                alpha_id="t",
                field_catalog=load_catalog_dir(Path("configs/fields")),
            ).to_dict(),
            "dependencies": {"fields": ["close"], "lookback_days": 10},
        },
        "settings": {
            "book_size": 20000000.0,
            "neutralization": "none",
            "pasteurize": "off",
            "test_period_years": 0,
        },
    }


@pytest.mark.asyncio
@mock.patch("app.services.backtest.load_catalog")
@mock.patch("app.services.backtest.load_trading_days")
@mock.patch("app.services.backtest.run_window_isolated")
async def test_execute_reraises_simulation_out_of_memory(
    mock_run_isolated, mock_days, mock_catalog
):
    import datetime as dt
    mock_days.return_value = [dt.date(2010, 1, 1) + dt.timedelta(days=i) for i in range(5000)]
    mock_run_isolated.side_effect = SimulationOutOfMemoryError(
        "Simulation vượt bộ nhớ của worker (mem_limit của container alpha-worker). "
        "Thử rút ngắn lookback / decay hoặc chia nhỏ biểu thức."
    )

    svc = BacktestService()
    with pytest.raises(SimulationOutOfMemoryError, match="vượt bộ nhớ"):
        await svc.execute(**_valid_run_payload())


@pytest.mark.asyncio
@mock.patch("app.consumer.get_conn")
@mock.patch("app.consumer.claim_run")
@mock.patch("app.consumer.fail_active_run", new_callable=mock.AsyncMock, return_value=True)
async def test_consumer_handles_out_of_memory_error(mock_fail_active, mock_claim, mock_get_conn):
    conn = mock.AsyncMock()
    mock_get_conn.return_value.__aenter__ = mock.AsyncMock(return_value=conn)
    mock_get_conn.return_value.__aexit__ = mock.AsyncMock(return_value=False)

    consumer = SimulationConsumer()
    consumer._redis = mock.AsyncMock()
    consumer._redis.acquire_lock = mock.AsyncMock(return_value=True)
    consumer._redis.set_job_status = mock.AsyncMock()
    consumer._redis.set_job_progress = mock.AsyncMock()
    consumer._redis.release_lock = mock.AsyncMock()

    consumer._producer = mock.AsyncMock()
    consumer._producer.send_and_wait = mock.AsyncMock()

    consumer._backtest_service = mock.AsyncMock()
    consumer._backtest_service.execute = mock.AsyncMock(
        side_effect=SimulationOutOfMemoryError(
            "Simulation vượt bộ nhớ của worker (mem_limit của container alpha-worker). "
            "Thử rút ngắn lookback / decay hoặc chia nhỏ biểu thức."
        )
    )

    event = {
        "simulation_id": "999",
        "data": {
            "alpha_id": 1,
            "artifact": {},
            "settings": {},
        },
    }

    await consumer._handle_simulation_created(event)

    consumer._redis.set_job_status.assert_awaited_with("999", "failed")

    assert mock_claim.await_count == 1
    assert mock_claim.await_args[0][1] == 999
    _call_conn, run_id, error_msg = mock_fail_active.await_args[0][:3]
    assert run_id == 999
    assert "vượt bộ nhớ" in error_msg

    consumer._redis.release_lock.assert_awaited_with("999")


def test_wait_result_raises_simulation_timeout_with_limit_in_message():
    from app.services.isolated import SimulationTimeoutError, run_isolated
    proc_holder = []
    with pytest.raises(SimulationTimeoutError) as exc_info:
        run_isolated(_slow_target, 5.0, timeout=0.5, _proc_holder=proc_holder)
    assert issubclass(SimulationTimeoutError, TimeoutError)
    assert "0.5" in str(exc_info.value)
    assert len(proc_holder) == 1
    assert not proc_holder[0].is_alive()


@pytest.mark.asyncio
async def test_in_process_path_timeout_uses_same_error(monkeypatch):
    from app.services.isolated import SimulationTimeoutError, run_window_isolated
    import app.services.backtest as bt
    monkeypatch.setattr(bt, "load_catalog", lambda _n: object())
    async def _slow_in_proc(**kwargs):
        await asyncio.sleep(5.0)
    monkeypatch.setattr("app.services.isolated._run_window_in_process", _slow_in_proc)
    with pytest.raises(SimulationTimeoutError) as exc_info:
        await run_window_isolated(timeout=0.1)
    assert "0.1" in str(exc_info.value)


def test_settings_defaults():
    from app.config import Settings as LocalSettings
    from app.config_k8s import Settings as K8sSettings
    assert LocalSettings.simulation_timeout_seconds == 1800
    assert LocalSettings.kafka_max_poll_interval_ms == 3600000
    assert K8sSettings.simulation_timeout_seconds == 1800
    assert K8sSettings.kafka_max_poll_interval_ms == 3600000


def test_success_reports_child_rusage():
    m = UsageMeter()
    assert run_isolated(_alloc_and_return, 200, meter=m) == "ok"
    assert m.total.peak_rss_mb >= 190 and m.total.cpu_seconds > 0 and m.total.wall_seconds > 0


def test_python_error_still_reports_usage():
    m = UsageMeter()
    with pytest.raises(ValueError):
        run_isolated(_boom, meter=m)
    assert m.total.wall_seconds > 0 and m.total.peak_rss_mb is not None


def test_killed_child_still_reports_sampled_peak():
    m = UsageMeter()
    with pytest.raises(SimulationOutOfMemoryError):
        run_isolated(_alloc_and_die, 200, meter=m)
    assert m.total.peak_rss_mb >= 150


def test_timeout_reports_usage():
    m = UsageMeter()
    with pytest.raises(SimulationTimeoutError):
        run_isolated(_slow_target, 5.0, timeout=0.6, meter=m)
    assert m.total.wall_seconds >= 0.5
    assert m.total.peak_rss_mb is not None
    assert m.total.cpu_seconds is not None


@pytest.mark.asyncio
async def test_cancel_stops_sampler_and_records_usage():
    m = UsageMeter()
    t = asyncio.create_task(run_window_isolated(_target_fn=_slow_target, seconds=5.0, meter=m))
    await asyncio.sleep(0.6)
    t.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t
    assert m.total.wall_seconds is not None
    assert not any(th.name.startswith("proc-sampler") for th in threading.enumerate())


def test_two_calls_accumulate():
    m = UsageMeter()
    run_isolated(_ok, 1, meter=m)
    w1 = m.total.wall_seconds
    run_isolated(_ok, 2, meter=m)
    assert m.total.wall_seconds > w1


def test_meter_none_keeps_old_behaviour():
    assert run_isolated(_ok, 3) == 6


def test_child_peak_not_inherited_from_parent_high_water():
    buf = bytearray(600 * 1024 * 1024)
    for i in range(0, len(buf), 4096):
        buf[i] = 1
    del buf
    m = UsageMeter()
    assert run_isolated(_ok, 1, meter=m) == 2
    assert m.total.peak_rss_mb < 200


@pytest.mark.asyncio
async def test_in_process_branch_leaves_meter_empty(monkeypatch):
    import app.services.backtest as bt
    from app.services.resource_meter import Usage
    monkeypatch.setattr(bt, "load_catalog", lambda _n: object())
    async def _fast_in_proc(**kwargs):
        return "in-process"
    monkeypatch.setattr("app.services.isolated._run_window_in_process", _fast_in_proc)
    m = UsageMeter()
    assert await run_window_isolated(meter=m) == "in-process"
    assert m.total == Usage.EMPTY
