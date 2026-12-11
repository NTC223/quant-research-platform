import random
import uuid
from unittest.mock import AsyncMock

import pytest

from app.services.stage_deferred import jittered_delay


def test_jittered_delay_stays_within_half_to_one_and_a_half_of_base():
    assert jittered_delay(60, rng=lambda: 0.0) == 30.0
    assert jittered_delay(60, rng=lambda: 0.5) == 60.0
    assert jittered_delay(60, rng=lambda: 0.999999) < 90.0


def test_jittered_delay_is_not_constant_across_calls():
    delays = {jittered_delay(60) for _ in range(50)}
    assert len(delays) > 1, "jitter phải ngẫu nhiên, không được trả hằng số"


@pytest.mark.asyncio
async def test_deferred_submission_schedules_republish_with_jitter(monkeypatch):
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
        raise StageDeferred("deferred", retry_after_s=60)

    monkeypatch.setattr(sub_mod, "run_stage2", _mock_stage2)
    monkeypatch.setattr(random, "random", lambda: 0.9)

    scheduled = []
    monkeypatch.setattr(
        sub_mod, "schedule_delayed_republish", lambda producer, **kw: scheduled.append(kw["delay_s"])
    )

    job = {
        "alpha_id": 1,
        "job_id": "11111111-1111-1111-1111-111111111111",
        "producer": AsyncMock(),
        "topic": "test.jobs",
    }
    res = await sub_mod.run_submission(conn, None, job)

    assert res["decision"] == "deferred"
    assert scheduled == [pytest.approx(60 * 1.4)]
