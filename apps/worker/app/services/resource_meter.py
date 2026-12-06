from __future__ import annotations

import os
import resource
import threading
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Usage:
    cpu_seconds: float | None
    wall_seconds: float | None
    peak_rss_mb: float | None

    def combine(self, other: "Usage") -> "Usage":
        return Usage(
            _add(self.cpu_seconds, other.cpu_seconds),
            _add(self.wall_seconds, other.wall_seconds),
            _max(self.peak_rss_mb, other.peak_rss_mb),
        )

    @property
    def cpu_usage_pct(self) -> float | None:
        if self.cpu_seconds is None or not self.wall_seconds:
            return None
        return round(self.cpu_seconds / self.wall_seconds * 100, 2)


Usage.EMPTY = Usage(None, None, None)  # type: ignore[attr-defined]


def _add(a: float | None, b: float | None) -> float | None:
    if a is None:
        return b
    if b is None:
        return a
    return a + b


def _max(a: float | None, b: float | None) -> float | None:
    if a is None:
        return b
    if b is None:
        return a
    return max(a, b)


class UsageMeter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._total = Usage.EMPTY

    def add(self, u: Usage) -> None:
        with self._lock:
            self._total = self._total.combine(u)

    @property
    def total(self) -> Usage:
        with self._lock:
            return self._total


def read_proc_usage(pid: int) -> tuple[float, float] | None:
    try:
        with open(f"/proc/{pid}/stat") as f:
            stat = f.read()
        with open(f"/proc/{pid}/status") as f:
            status = f.read()
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        return None
    except OSError:
        return None
    try:
        fields = stat[stat.rindex(")") + 2:].split()
        ticks = int(fields[11]) + int(fields[12])
        cpu = ticks / os.sysconf("SC_CLK_TCK")
        hwm_kb = None
        for line in status.splitlines():
            if line.startswith("VmHWM:"):
                hwm_kb = int(line.split()[1])
                break
        if hwm_kb is None:
            return None
    except (ValueError, IndexError):
        return None
    return cpu, hwm_kb / 1024


def _self_vmhwm_mb() -> float | None:
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmHWM:"):
                    return int(line.split()[1]) / 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def self_rusage() -> tuple[float, float | None]:
    ru = resource.getrusage(resource.RUSAGE_SELF)
    return ru.ru_utime + ru.ru_stime, _self_vmhwm_mb()


class ProcSampler:
    def __init__(self, pid: int, interval: float = 0.25) -> None:
        self._pid = pid
        self._interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last: tuple[float, float] | None = None

    def _sample(self) -> None:
        s = read_proc_usage(self._pid)
        if s is not None:
            self._last = s

    def _run(self) -> None:
        while not self._stop.is_set():
            self._sample()
            self._stop.wait(self._interval)

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(
            target=self._run, name=f"proc-sampler-{self._pid}", daemon=True
        )
        self._thread.start()

    def stop(self) -> tuple[float, float] | None:
        if self._thread is not None:
            self._stop.set()
            self._thread.join()
            self._thread = None
            self._sample()
        return self._last
