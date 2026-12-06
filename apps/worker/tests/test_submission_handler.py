from contextlib import asynccontextmanager

import pytest
from app.services.submission import ADMIT_LOCK_KEY, admit_with_delta_recheck


class FakeConn:
    def __init__(self, live_rows):
        self.live_rows = live_rows
        self.order = []
        self.in_tx = False

    async def execute(self, sql, *a):
        assert self.in_tx, f"execute({sql!r}) chạy ngoài transaction -- CS mất tác dụng"
        if "pg_advisory_xact_lock" in sql:
            self.order.append("lock")
        elif "pool.member" in sql or "pool_alpha_stop_params" in sql or "verdict = 'admitted'" in sql:
            self.order.append("write")
        return None

    async def fetch(self, sql, *a):
        assert self.in_tx, f"fetch({sql!r}) chạy ngoài transaction -- CS mất tác dụng"
        self.order.append("read_live")
        return self.live_rows

    async def fetchrow(self, sql, *a):
        assert self.in_tx, f"fetchrow({sql!r}) chạy ngoài transaction -- CS mất tác dụng"
        return None

    async def fetchval(self, sql, *a):
        assert self.in_tx, f"fetchval({sql!r}) chạy ngoài transaction -- CS mất tác dụng"
        return None

    @asynccontextmanager
    async def transaction(self):
        self.in_tx = True
        try:
            yield
        finally:
            self.in_tx = False


@pytest.mark.asyncio
async def test_lock_is_taken_before_reading_the_live_set():
    conn = FakeConn([])

    async def _recheck(_ids):
        return True, None

    await admit_with_delta_recheck(conn, alpha_id=1, snapshot_ids=[9], recheck=_recheck)
    assert conn.order[0] == "lock", "đọc S' trước khi giành lock là mở lại đúng race đã đóng"
    assert conn.order[-1] == "write", "ghi live phải nằm trong cùng transaction giữ lock"


@pytest.mark.asyncio
async def test_delta_is_empty_when_pool_unchanged():
    conn = FakeConn([{"alpha_id": 9}])
    seen = []

    async def _recheck(ids):
        seen.append(list(ids))
        return True, None

    ok, _ = await admit_with_delta_recheck(conn, alpha_id=1, snapshot_ids=[9], recheck=_recheck)
    assert ok and seen == [[]], "pool không đổi -> D rỗng -> không tính lại ρ nào"


@pytest.mark.asyncio
async def test_alpha_that_went_live_during_os_is_rechecked_inside_the_lock():
    conn = FakeConn([{"alpha_id": 9}, {"alpha_id": 77}])
    seen = []

    async def _recheck(ids):
        seen.append(list(ids))
        return False, 77

    ok, against = await admit_with_delta_recheck(conn, alpha_id=1, snapshot_ids=[9], recheck=_recheck)
    assert seen == [[77]] and not ok and against == 77
    assert "write" not in conn.order, "reject rồi mà vẫn ghi live"


@pytest.mark.asyncio
async def test_the_candidate_itself_is_never_in_the_delta():
    conn = FakeConn([{"alpha_id": 1}])
    seen = []

    async def _recheck(ids):
        seen.append(list(ids))
        return True, None

    await admit_with_delta_recheck(conn, alpha_id=1, snapshot_ids=[], recheck=_recheck)
    assert seen == [[]]


@pytest.mark.asyncio
async def test_run_submission_catches_stage_deferred_and_requeues(monkeypatch):
    import uuid
    from unittest.mock import AsyncMock
    from app.services.stage2 import StageDeferred
    import app.services.submission as sub_mod

    conn = AsyncMock()
    conn.fetchrow.side_effect = [
        {
            "id": 10,
            "alpha_id": 1,
            "job_id": uuid.UUID("11111111-1111-1111-1111-111111111111"),
            "is_run_id": 100,
            "os_run_id": None,
            "stage": "is",
            "verdict": None,
            "reason": None,
            "state": "os_testing",
        },
        {"settings": '{"universe": "TOP3000"}'},
    ]

    monkeypatch.setattr(sub_mod, "_gate_still_passes", AsyncMock(return_value=True))

    async def _mock_stage2(*args, **kwargs):
        raise StageDeferred("deferred", retry_after_s=45)

    monkeypatch.setattr(sub_mod, "run_stage2", _mock_stage2)

    producer = AsyncMock()
    producer.send_and_wait = AsyncMock()

    job = {
        "alpha_id": 1,
        "job_id": "11111111-1111-1111-1111-111111111111",
        "producer": producer,
        "topic": "test.jobs",
    }

    res = await sub_mod.run_submission(conn, None, job)

    assert res["decision"] == "deferred"
    assert res["retry_after_s"] == 45
    assert not producer.send_and_wait.called, "Không được publish lại ngay lập tức (phải có trễ)"
    sub_mod.cancel_delayed_republishes()


@pytest.mark.asyncio
async def test_delayed_republish_publishes_after_delay(monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock
    import app.services.submission as sub_mod

    sleep_calls = []

    async def _mock_sleep(s):
        sleep_calls.append(s)

    monkeypatch.setattr(asyncio, "sleep", _mock_sleep)

    producer = AsyncMock()
    producer.send_and_wait = AsyncMock()

    task = sub_mod.schedule_delayed_republish(
        producer=producer,
        topic="submission.jobs",
        alpha_id=1,
        job_id="test-job",
        delay_s=60.0,
    )

    await task
    assert sleep_calls == [60.0]
    assert producer.send_and_wait.called
    assert producer.send_and_wait.call_args[0][0] == "submission.jobs"

