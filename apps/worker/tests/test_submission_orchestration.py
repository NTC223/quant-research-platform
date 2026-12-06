import datetime as dt
import polars as pl
import pytest

from app.services import submission as sub

JOB = {
    "job_id": "11111111-1111-1111-1111-111111111111",
    "alpha_id": 7,
    "is_run_id": 4501,
    "settings": {"universe": "STUB5"},
    "thresholds": {"corr_threshold": 0.70, "corr_sharpe_margin": 1.1,
                   "min_overlap_days": 252, "corr_window_years": 4},
}


class FakeSvc:
    def __init__(self, sharpe=2.0, returns=0.1):
        self.sharpe, self.returns = sharpe, returns
        self.calls = 0

    async def execute_os(self, run_id, artifact, settings, build_id, progress_callback=None):
        self.calls += 1
        return {"sharpe": self.sharpe, "returns": self.returns,
                "anchor_date": dt.date(2025, 1, 1),
                "os_start_date": dt.date(2023, 1, 2), "os_end_date": dt.date(2025, 1, 1)}


from app.services.stage1 import Stage1Result
from app.services.stage2 import Stage2Result


@pytest.fixture
def patched(monkeypatch):
    monkeypatch.setattr(sub, "upsert_os_run", lambda *a, **k: _async(9001))
    monkeypatch.setattr(sub, "_load_artifact", lambda *a, **k: _async({"x": 1}))
    monkeypatch.setattr(sub, "_is_build_id", lambda *a, **k: _async("BUILD_IS"))
    monkeypatch.setattr(sub, "_gate_still_passes", lambda *a, **k: _async(True))
    monkeypatch.setattr(sub, "run_stage1", lambda *a, **k: _async(
        Stage1Result(passed=True, against=None, rho=None, checks=[])
    ))

    async def _mock_stage2(conn, backtest_service, *, alpha_id, job_id, is_run_id, settings, universe):
        os_metrics = await backtest_service.execute_os(9001, {"x": 1}, settings, "BUILD_IS")
        passed = (os_metrics["sharpe"] >= 0.5)
        return Stage2Result(
            passed=passed,
            os_run_id=9001,
            sharpe_os=os_metrics["sharpe"],
            sharpe_is=1.5,
            fail=None,
            checks=[],
        )

    monkeypatch.setattr(sub, "run_stage2", _mock_stage2)


def _async(value):
    async def _c():
        return value
    return _c()


@pytest.mark.asyncio
async def test_stale_gate_is_errored_not_rejected(monkeypatch, patched):
    monkeypatch.setattr(sub, "_gate_still_passes", lambda *a, **k: _async(False))
    out = await sub.run_submission(_FakeConn(), FakeSvc(), JOB)
    assert out["decision"] == "errored" and out["reason"] == "gate_stale"


@pytest.mark.asyncio
async def test_os_failure_short_circuits_before_correlation(monkeypatch, patched):
    svc = FakeSvc(sharpe=-0.5, returns=-0.2)
    called = {"corr": 0}
    monkeypatch.setattr(sub, "decide_correlation",
                        lambda *a, **k: called.__setitem__("corr", 1))
    out = await sub.run_submission(_FakeConn(), svc, JOB)
    assert out["decision"] == "rejected"
    assert called["corr"] == 0, "short-circuit hỏng: vẫn chạy correlation sau khi OS trượt"


@pytest.mark.asyncio
async def test_os_run_is_created_exactly_once_per_job(patched):
    svc = FakeSvc()
    await sub.run_submission(_FakeConn(), svc, JOB)
    assert svc.calls == 1


class _FakeConn:
    def transaction(self):
        class _Tx:
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return None
        return _Tx()

    async def execute(self, *a): return None
    async def fetch(self, *a): return []
    async def fetchval(self, *a): return None
    async def fetchrow(self, sql, *a):
        if "alpha_submission" in sql:
            return {
                "id": 1,
                "alpha_id": 7,
                "job_id": "11111111-1111-1111-1111-111111111111",
                "is_run_id": 4501,
                "os_run_id": None,
                "stage": "is",
                "verdict": None,
                "reason": None,
                "state": "submitted",
            }
        if "alpha_runs" in sql or "alpha" in sql:
            return {
                "settings": {"universe": "TOP3000"},
                "settings_resolved": {"universe": "TOP3000"},
                "universe": "TOP3000",
                "anchor_date": dt.date(2025, 1, 1),
            }
        if "backtest_info" in sql:
            return {"is_start_date": dt.date(2023, 1, 2), "is_end_date": dt.date(2025, 1, 1), "sharpe": 1.5, "returns": 0.1}
        return None
