import builtins
import errno
import os
import subprocess
import sys
import time

from app.services.resource_meter import (
    ProcSampler,
    Usage,
    UsageMeter,
    read_proc_usage,
    self_rusage,
)


def test_combine_sums_cpu_wall_and_maxes_peak():
    a = Usage(1.0, 2.0, 100.0)
    b = Usage(0.5, 1.0, 300.0)
    assert a.combine(b) == Usage(1.5, 3.0, 300.0)


def test_combine_none_is_identity():
    assert Usage.EMPTY.combine(Usage(1.0, None, 5.0)) == Usage(1.0, None, 5.0)
    assert Usage.EMPTY.combine(Usage.EMPTY) == Usage.EMPTY
    assert Usage(1.0, None, 5.0).combine(Usage.EMPTY) == Usage(1.0, None, 5.0)


def test_cpu_usage_pct():
    assert Usage(3.0, 2.0, None).cpu_usage_pct == 150.0
    assert Usage(3.0, 0.0, None).cpu_usage_pct is None
    assert Usage(None, 2.0, None).cpu_usage_pct is None
    assert Usage(3.0, None, None).cpu_usage_pct is None


def test_meter_accumulates_across_adds():
    m = UsageMeter()
    assert m.total == Usage.EMPTY
    m.add(Usage(1, 1, 10))
    m.add(Usage(2, 2, 5))
    assert m.total == Usage(3, 3, 10)


def test_read_proc_usage_self():
    cpu, peak = read_proc_usage(os.getpid())
    assert cpu >= 0 and peak > 1


def test_read_proc_usage_missing_pid_returns_none():
    assert read_proc_usage(2**22 + 12345) is None


def test_read_proc_usage_stray_oserror_returns_none(monkeypatch):
    def _eio(*a, **k):
        raise OSError(errno.EIO, "Input/output error")
    monkeypatch.setattr(builtins, "open", _eio)
    assert read_proc_usage(os.getpid()) is None


def test_self_rusage_peak_none_when_vmhwm_unreadable(monkeypatch):
    def _eio(*a, **k):
        raise OSError(errno.EIO, "Input/output error")
    monkeypatch.setattr(builtins, "open", _eio)
    cpu, peak = self_rusage()
    assert cpu >= 0 and peak is None


def test_self_rusage():
    cpu, peak = self_rusage()
    assert cpu >= 0 and peak > 1


def test_sampler_stop_without_start_is_safe():
    s = ProcSampler(os.getpid())
    assert s.stop() is None
    assert s.stop() is None


def test_sampler_sees_child_peak():
    code = (
        "import time\n"
        "b = bytearray(200*1024*1024)\n"
        "for i in range(0, len(b), 4096): b[i] = 1\n"
        "time.sleep(1.5)\n"
    )
    child = subprocess.Popen([sys.executable, "-c", code])
    sampler = ProcSampler(child.pid, interval=0.05)
    sampler.start()
    child.wait()
    sample = sampler.stop()
    assert sample is not None
    cpu, peak = sample
    assert peak >= 190
    assert cpu >= 0
    assert sampler.stop() == sample
