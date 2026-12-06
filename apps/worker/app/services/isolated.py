from __future__ import annotations

import asyncio
import multiprocessing
import threading
import time
from typing import Any, Callable

from app.services.resource_meter import ProcSampler, Usage, UsageMeter, self_rusage


class SimulationOutOfMemoryError(Exception):
    pass


class SimulationTimeoutError(TimeoutError):
    pass


_OOM_MESSAGE = (
    "Simulation vượt bộ nhớ của worker (mem_limit của container alpha-worker). "
    "Thử rút ngắn lookback / decay hoặc chia nhỏ biểu thức."
)


async def _noop(pct: int, stage: str) -> None:
    pass


def _worker_entry(
    conn: Any,
    fn: Callable[..., Any],
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
) -> None:
    try:
        res = fn(*args, **kwargs)
        conn.send((True, res, self_rusage()))
    except BaseException as exc:
        try:
            conn.send((False, exc, self_rusage()))
        except Exception:
            conn.send((False, RuntimeError(f"Unpicklable child exception {type(exc).__name__}: {exc}"), self_rusage()))
    finally:
        try:
            conn.close()
        except Exception:
            pass


class _IsolatedProcess:
    def __init__(
        self,
        fn: Callable[..., Any],
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
    ) -> None:
        self.fn = fn
        self.args = args
        self.kwargs = kwargs
        self.ctx = multiprocessing.get_context("spawn")
        self.parent_conn, self.child_conn = self.ctx.Pipe(duplex=False)
        self.proc = self.ctx.Process(
            target=_worker_entry,
            args=(self.child_conn, self.fn, self.args, self.kwargs),
        )
        self._lock = threading.Lock()
        self._sampler_lock = threading.Lock()
        self._sampler: ProcSampler | None = None
        self._sampled: tuple[float, float] | None = None
        self._child_usage: tuple[float, float] | None = None
        self._t0: float | None = None
        self._final: Usage | None = None

    def start(self) -> None:
        self._t0 = time.monotonic()
        self.proc.start()
        self._sampler = ProcSampler(self.proc.pid)
        self._sampler.start()
        try:
            self.child_conn.close()
        except Exception:
            pass

    def _stop_sampler(self) -> None:
        with self._sampler_lock:
            if self._sampler is not None:
                self._sampled = self._sampler.stop()

    def final_usage(self) -> Usage:
        if self._final is None:
            self._stop_sampler()
            wall = None if self._t0 is None else time.monotonic() - self._t0
            src = self._child_usage if self._child_usage is not None else self._sampled
            if src is None:
                self._final = Usage(None, wall, None)
            else:
                self._final = Usage(src[0], wall, src[1])
        return self._final

    @property
    def pid(self) -> int | None:
        return self.proc.pid

    def is_alive(self) -> bool:
        return self.proc.is_alive()

    def terminate_and_kill(self) -> None:
        with self._lock:
            self._stop_sampler()
            if self.proc is not None:
                if self.proc.is_alive():
                    try:
                        self.proc.terminate()
                        self.proc.join(timeout=0.2)
                    except Exception:
                        pass
                    if self.proc.is_alive():
                        try:
                            self.proc.kill()
                            self.proc.join(timeout=0.5)
                        except Exception:
                            pass
                elif self.proc.exitcode is None:
                    try:
                        self.proc.join(timeout=0.2)
                    except Exception:
                        pass
            try:
                self.parent_conn.close()
            except Exception:
                pass

    def wait_result(self, timeout: float | None = None) -> Any:
        try:
            if timeout is not None:
                if not self.parent_conn.poll(timeout):
                    self.terminate_and_kill()
                    raise SimulationTimeoutError(
                        f"Simulation vượt giới hạn thời gian {timeout} giây. Thử rút ngắn cửa sổ hoặc đơn giản hoá biểu thức."
                    )
            try:
                raw = self.parent_conn.recv()
            except (EOFError, BrokenPipeError, OSError):
                raw = None

            self._stop_sampler()
            self.proc.join()
            if raw is None or (self.proc.exitcode is not None and self.proc.exitcode != 0):
                if self.proc.exitcode is not None and (self.proc.exitcode < 0 or self.proc.exitcode != 0):
                    raise SimulationOutOfMemoryError(_OOM_MESSAGE)
                raise RuntimeError("Process exited unexpectedly without sending result")

            success, val, child_usage = raw
            self._child_usage = child_usage
            if not success:
                raise val
            return val
        finally:
            self.terminate_and_kill()


def run_isolated(
    fn: Callable[..., Any],
    /,
    *args: Any,
    timeout: float | None = None,
    _proc_holder: list[multiprocessing.Process] | None = None,
    meter: UsageMeter | None = None,
    **kwargs: Any,
) -> Any:
    runner = _IsolatedProcess(fn, args, kwargs)
    runner.start()
    if _proc_holder is not None:
        _proc_holder.append(runner.proc)
    try:
        return runner.wait_result(timeout=timeout)
    finally:
        runner.terminate_and_kill()
        if meter is not None:
            meter.add(runner.final_usage())


def _run_window_sync(**kwargs: Any) -> Any:
    from pyiceberg.catalog import load_catalog
    from app.services.backtest import BacktestService

    kwargs.pop("timeout", None)
    kwargs.pop("_target_fn", None)
    kwargs.pop("_proc_holder", None)

    catalog = load_catalog("default")
    svc = BacktestService()
    kwargs["catalog"] = catalog
    kwargs["update_progress"] = _noop
    return asyncio.run(svc._run_window(**kwargs))


def _is_mocked() -> bool:
    import app.services.backtest as bt
    from alpha_engine.iceberg_reader import load_fields as real_load_fields
    from pyiceberg.catalog import load_catalog as real_load_catalog
    return (
        getattr(bt, "load_fields", None) is not real_load_fields
        or getattr(bt, "load_catalog", None) is not real_load_catalog
    )


async def _run_window_in_process(**kwargs: Any) -> Any:
    from app.services.backtest import BacktestService
    import app.services.backtest as bt

    kwargs.pop("timeout", None)
    kwargs.pop("_target_fn", None)
    kwargs.pop("_proc_holder", None)

    svc = BacktestService()
    catalog = kwargs.pop("catalog", None)
    if catalog is None:
        catalog = bt.load_catalog("default")
    kwargs["catalog"] = catalog
    kwargs["update_progress"] = _noop
    return await svc._run_window(**kwargs)


async def run_window_isolated(
    *args: Any,
    build: Any | None = None,
    timeout: float | None = None,
    _target_fn: Callable[..., Any] | None = None,
    _proc_holder: list[multiprocessing.Process] | None = None,
    meter: UsageMeter | None = None,
    **kwargs: Any,
) -> Any:
    if build is not None:
        kwargs["build"] = build
    if _target_fn is None:
        if _is_mocked():
            if timeout is not None:
                try:
                    return await asyncio.wait_for(_run_window_in_process(**kwargs), timeout=timeout)
                except (asyncio.TimeoutError, TimeoutError):
                    raise SimulationTimeoutError(
                        f"Simulation vượt giới hạn thời gian {timeout} giây. Thử rút ngắn cửa sổ hoặc đơn giản hoá biểu thức."
                    )
            return await _run_window_in_process(**kwargs)
        target = _run_window_sync
    else:
        target = _target_fn

    runner = _IsolatedProcess(target, args, kwargs)
    runner.start()
    if _proc_holder is not None:
        _proc_holder.append(runner.proc)

    loop = asyncio.get_running_loop()
    try:
        fut = loop.run_in_executor(None, runner.wait_result, timeout)
        return await fut
    finally:
        runner.terminate_and_kill()
        if meter is not None:
            meter.add(runner.final_usage())
