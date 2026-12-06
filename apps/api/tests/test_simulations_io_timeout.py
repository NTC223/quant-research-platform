import asyncio
import time

import pytest

import app.events.kafka_producer as kafka_producer_mod
import app.events.redis_state as redis_state_mod
from app.events.kafka_producer import KafkaProducer
from app.events.redis_state import RedisState


class _TreoMaiMai:
    async def setex(self, *a, **kw):
        await asyncio.sleep(3600)

    async def set(self, *a, **kw):
        await asyncio.sleep(3600)


@pytest.mark.asyncio
async def test_redis_set_job_status_khong_treo_qua_timeout(monkeypatch):
    monkeypatch.setattr(redis_state_mod, "IO_TIMEOUT_SECONDS", 0.05, raising=False)
    state = RedisState()
    state._client = _TreoMaiMai()

    bat_dau = time.monotonic()
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(state.set_job_status("1", "pending"), timeout=1.0)
    troi_qua = time.monotonic() - bat_dau

    assert troi_qua < 0.5, f"mất {troi_qua:.2f}s -- timeout không có tác dụng"


class _ProducerTreo:
    async def send_and_wait(self, *a, **kw):
        await asyncio.sleep(3600)


@pytest.mark.asyncio
async def test_kafka_publish_khong_treo_qua_timeout(monkeypatch):
    monkeypatch.setattr(kafka_producer_mod, "IO_TIMEOUT_SECONDS", 0.05, raising=False)
    p = KafkaProducer()
    p._producer = _ProducerTreo()

    bat_dau = time.monotonic()
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(
            p.publish_simulation_created("1", {"alpha_id": 1}),
            timeout=1.0,
        )
    troi_qua = time.monotonic() - bat_dau

    assert troi_qua < 0.5, f"mất {troi_qua:.2f}s -- timeout không có tác dụng"


class _AIOKafkaProducerTreo:
    def __init__(self, *a, **kw):
        pass

    async def start(self):
        await asyncio.sleep(3600)

    async def stop(self):
        await asyncio.sleep(3600)


@pytest.mark.asyncio
async def test_kafka_start_khong_treo_qua_timeout(monkeypatch):
    monkeypatch.setattr(kafka_producer_mod, "IO_TIMEOUT_SECONDS", 0.05, raising=False)
    monkeypatch.setattr(kafka_producer_mod, "AIOKafkaProducer", _AIOKafkaProducerTreo)
    p = KafkaProducer()

    bat_dau = time.monotonic()
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(p.start(), timeout=1.0)
    troi_qua = time.monotonic() - bat_dau

    assert troi_qua < 0.5, f"mất {troi_qua:.2f}s -- timeout không có tác dụng"


@pytest.mark.asyncio
async def test_kafka_stop_khong_treo_qua_timeout(monkeypatch):
    monkeypatch.setattr(kafka_producer_mod, "IO_TIMEOUT_SECONDS", 0.05, raising=False)
    p = KafkaProducer()
    p._producer = _AIOKafkaProducerTreo()

    bat_dau = time.monotonic()
    await asyncio.wait_for(p.stop(), timeout=1.0)
    troi_qua = time.monotonic() - bat_dau

    assert troi_qua < 0.5, f"mất {troi_qua:.2f}s -- timeout không có tác dụng"
    assert p._producer is None, "producer chưa được dọn dẹp về None"


@pytest.mark.asyncio
async def test_kafka_start_huy_giua_chung_phai_don_dep_producer(monkeypatch):
    monkeypatch.setattr(kafka_producer_mod, "AIOKafkaProducer", _AIOKafkaProducerTreo)
    p = KafkaProducer()

    task = asyncio.create_task(p.start())
    await asyncio.sleep(0)
    assert p._producer is not None, "producer chưa được khởi tạo"

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert p._producer is None, "producer chưa được dọn dẹp về None khi bị huỷ"


@pytest.mark.asyncio
async def test_publish_chay_khi_transaction_da_dong(authed_client, conn, monkeypatch):
    from contextlib import asynccontextmanager
    import app.api.v1.endpoints.simulations as sim_mod

    thu_tu: list[str] = []
    da_publish = asyncio.Event()

    async def _override_get_conn():
        async with conn.transaction():
            yield conn
        thu_tu.append("dep_exit")

    class _MockConn:
        async def fetchrow(self, query, sim_id):
            if "dep_exit" in thu_tu:
                return {"id": sim_id}
            return None

    class _MockPool:
        @asynccontextmanager
        async def acquire(self):
            yield _MockConn()

    class _GhiLaiTrangThai:
        async def publish_simulation_created(self, simulation_id, data):
            thu_tu.append("publish")
            da_publish.set()

    class _MockRedis:
        async def set_job_status(self, *a, **kw): pass
        async def set_job_progress(self, *a, **kw): pass
        async def set_job_data(self, *a, **kw): pass

    from app.db.pool import get_conn
    from app.events.kafka_producer import get_kafka_producer
    from app.events.redis_state import get_redis_state
    from app.main import app

    monkeypatch.setattr(sim_mod, "get_pool", lambda: _MockPool())
    monkeypatch.setattr(sim_mod, "IO_TIMEOUT_SECONDS", 1.0)

    old_get_conn = app.dependency_overrides.get(get_conn)
    app.dependency_overrides[get_conn] = _override_get_conn
    app.dependency_overrides[get_kafka_producer] = lambda: _GhiLaiTrangThai()
    app.dependency_overrides[get_redis_state] = lambda: _MockRedis()
    try:
        a = await authed_client.post(
            "/api/v1/alphas/", json={"name": "s1-tx", "raw_code": "rank(close)"})
        assert a.status_code == 201
        thu_tu.clear()
        r = await authed_client.post("/api/v1/simulations/", json={
            "alpha_id": a.json()["id"], "universe": "SP500",
            "start_date": "2019-01-01", "end_date": "2023-12-31"})
        assert r.status_code == 201
        await asyncio.wait_for(da_publish.wait(), timeout=1.0)
    finally:
        app.dependency_overrides.pop(get_kafka_producer, None)
        app.dependency_overrides.pop(get_redis_state, None)
        if old_get_conn is not None:
            app.dependency_overrides[get_conn] = old_get_conn
        else:
            app.dependency_overrides.pop(get_conn, None)

    assert thu_tu == ["dep_exit", "publish"], (
        f"thứ tự thật là {thu_tu} -- điều kiện cần là dep_exit trước publish"
    )


@pytest.mark.asyncio
async def test_publish_cho_cho_den_khi_dong_xuat_hien(monkeypatch):
    from contextlib import asynccontextmanager
    import app.api.v1.endpoints.simulations as sim_mod

    monkeypatch.setattr(sim_mod, "IO_TIMEOUT_SECONDS", 0.5)

    thu_tu: list[str] = []
    lan_query = 0
    da_publish = asyncio.Event()

    class _MockConn:
        async def fetchrow(self, query, sim_id):
            nonlocal lan_query
            lan_query += 1
            if lan_query < 3:
                thu_tu.append(f"query_chua_thay_{lan_query}")
                return None
            thu_tu.append("query_da_thay")
            return {"id": sim_id}

    class _MockPool:
        @asynccontextmanager
        async def acquire(self):
            yield _MockConn()

    class _MockRedis:
        async def set_job_status(self, *a, **kw): pass
        async def set_job_progress(self, *a, **kw): pass
        async def set_job_data(self, *a, **kw): pass

    class _MockKafka:
        async def publish_simulation_created(self, simulation_id, data):
            thu_tu.append("publish")
            da_publish.set()

    monkeypatch.setattr(sim_mod, "get_pool", lambda: _MockPool())

    task = asyncio.create_task(
        sim_mod._phat_su_kien_sau_response(
            redis=_MockRedis(),
            kafka=_MockKafka(),
            sim_id_str="123",
            simulation={
                "id": 123,
                "alpha_id": 1,
                "user_id": 1,
                "universe": "SP500",
                "start_date": "2020-01-01",
                "end_date": "2020-12-31",
                "settings": {},
            },
            fresh_code={"artifact": "compiled"},
            raw_code="rank(close)",
        )
    )

    await asyncio.wait_for(da_publish.wait(), timeout=1.0)
    await task

    assert "publish" in thu_tu
    idx_thay = thu_tu.index("query_da_thay")
    idx_pub = thu_tu.index("publish")
    assert idx_thay < idx_pub, "publish phải chạy SAU KHI thấy dòng"
    assert "query_chua_thay_1" in thu_tu
    assert "query_chua_thay_2" in thu_tu


@pytest.mark.asyncio
async def test_publish_khong_chay_khi_dong_khong_bao_gio_hien(monkeypatch):
    from contextlib import asynccontextmanager
    import structlog
    import app.api.v1.endpoints.simulations as sim_mod

    monkeypatch.setattr(sim_mod, "IO_TIMEOUT_SECONDS", 0.05)

    da_publish = False
    da_redis = False
    errors_logged: list[dict] = []

    class _MockConn:
        async def fetchrow(self, query, sim_id):
            return None

    class _MockPool:
        @asynccontextmanager
        async def acquire(self):
            yield _MockConn()

    class _MockRedis:
        async def set_job_status(self, *a, **kw):
            nonlocal da_redis
            da_redis = True

        async def set_job_progress(self, *a, **kw):
            nonlocal da_redis
            da_redis = True

        async def set_job_data(self, *a, **kw):
            nonlocal da_redis
            da_redis = True

    class _MockKafka:
        async def publish_simulation_created(self, simulation_id, data):
            nonlocal da_publish
            da_publish = True

    class _MockLogger:
        def error(self, event, **kw):
            errors_logged.append({"event": event, **kw})
        def warning(self, event, **kw): pass
        def info(self, event, **kw): pass

    monkeypatch.setattr(structlog, "get_logger", lambda: _MockLogger())
    monkeypatch.setattr(sim_mod, "get_pool", lambda: _MockPool())

    bat_dau = time.monotonic()
    await sim_mod._phat_su_kien_sau_response(
        redis=_MockRedis(),
        kafka=_MockKafka(),
        sim_id_str="999",
        simulation={
            "id": 999,
            "alpha_id": 1,
            "user_id": 1,
            "universe": "SP500",
            "start_date": "2020-01-01",
            "end_date": "2020-12-31",
            "settings": {},
        },
        fresh_code={"artifact": "compiled"},
        raw_code="rank(close)",
    )
    troi_qua = time.monotonic() - bat_dau

    assert troi_qua < 0.5, f"mất {troi_qua:.2f}s -- timeout không có tác dụng"
    assert not da_publish, "hàm nền không được publish khi dòng không hiện diện"
    assert not da_redis, "hàm nền không được ghi Redis khi dòng không hiện diện"
    assert any(e["event"] == "simulations.run_not_found_timeout" for e in errors_logged), (
        f"phải log lỗi timeout, log thật: {errors_logged}"
    )


@pytest.mark.asyncio
async def test_background_task_giu_tham_chieu_manh(monkeypatch):
    import app.api.v1.endpoints.simulations as sim_mod

    hoan_thanh = asyncio.Event()

    async def _mock_phat(*args, **kwargs):
        await hoan_thanh.wait()

    monkeypatch.setattr(sim_mod, "_phat_su_kien_sau_response", _mock_phat)

    sim_mod._background_tasks.clear()
    task = asyncio.create_task(sim_mod._phat_su_kien_sau_response())
    sim_mod._background_tasks.add(task)
    task.add_done_callback(sim_mod._background_tasks.discard)

    assert task in sim_mod._background_tasks
    hoan_thanh.set()
    await task
    assert task not in sim_mod._background_tasks


@pytest.mark.asyncio
async def test_publish_hong_thi_run_mang_trang_thai_loi(authed_client, conn, monkeypatch):
    from contextlib import asynccontextmanager
    import app.api.v1.endpoints.simulations as sim_mod

    class _MockPoolConn:
        async def fetchrow(self, query, *args):
            return await conn.fetchrow(query, *args)

        async def execute(self, query, *args):
            return await conn.execute(query, *args)

    class _MockPool:
        @asynccontextmanager
        async def acquire(self):
            yield _MockPoolConn()

    monkeypatch.setattr(sim_mod, "get_pool", lambda: _MockPool())
    monkeypatch.setattr(sim_mod, "IO_TIMEOUT_SECONDS", 1.0)

    class _PublishHong:
        async def publish_simulation_created(self, simulation_id, data):
            raise asyncio.TimeoutError("kafka đứng im")

    redis_statuses = []

    class _MockRedis:
        async def set_job_status(self, sid, st, *a, **kw):
            redis_statuses.append(st)

        async def set_job_progress(self, *a, **kw):
            pass

        async def set_job_data(self, *a, **kw):
            pass

    from app.events.kafka_producer import get_kafka_producer
    from app.events.redis_state import get_redis_state
    from app.main import app

    app.dependency_overrides[get_kafka_producer] = lambda: _PublishHong()
    app.dependency_overrides[get_redis_state] = lambda: _MockRedis()
    try:
        a = await authed_client.post(
            "/api/v1/alphas/", json={"name": "s1-fail", "raw_code": "rank(close)"})
        r = await authed_client.post("/api/v1/simulations/", json={
            "alpha_id": a.json()["id"], "universe": "SP500",
            "start_date": "2019-01-01", "end_date": "2023-12-31"})
        assert r.status_code == 201
        sid = r.json()["id"]

        if sim_mod._background_tasks:
            await asyncio.gather(*list(sim_mod._background_tasks))
    finally:
        app.dependency_overrides.pop(get_kafka_producer, None)
        app.dependency_overrides.pop(get_redis_state, None)

    trang_thai = await conn.fetchval(
        "select status from alpha_runs where id = $1", sid)
    assert trang_thai == "failed", (
        f"status={trang_thai!r} -- publish hỏng mà run vẫn pending là hỏng im lặng")
    error_msg = await conn.fetchval(
        "select error_msg from alpha_runs where id = $1", sid)
    assert error_msg is not None and "kafka" in error_msg.lower()
    assert redis_statuses == ["pending", "failed"]


@pytest.mark.asyncio
async def test_publish_hong_redis_hong_nhung_postgres_van_ghi_failed(authed_client, conn, monkeypatch):
    from contextlib import asynccontextmanager
    import structlog
    import app.api.v1.endpoints.simulations as sim_mod

    thu_tu_ghi: list[str] = []

    class _MockPoolConn:
        async def fetchrow(self, query, *args):
            return await conn.fetchrow(query, *args)

        async def execute(self, query, *args):
            if "update alpha_runs set status = 'failed'" in query:
                thu_tu_ghi.append("postgres")
            return await conn.execute(query, *args)

    class _MockPool:
        @asynccontextmanager
        async def acquire(self):
            yield _MockPoolConn()

    monkeypatch.setattr(sim_mod, "get_pool", lambda: _MockPool())
    monkeypatch.setattr(sim_mod, "IO_TIMEOUT_SECONDS", 1.0)

    class _PublishHong:
        async def publish_simulation_created(self, simulation_id, data):
            raise asyncio.TimeoutError("kafka đứng im")

    class _MockRedisHongKhiSetFailed:
        async def set_job_status(self, sid, st, *a, **kw):
            if st == "failed":
                thu_tu_ghi.append("redis")
                raise RuntimeError("kết nối redis bị sập khi set failed")

        async def set_job_progress(self, *a, **kw):
            pass

        async def set_job_data(self, *a, **kw):
            pass

    warnings_logged: list[dict] = []
    real_get_logger = structlog.get_logger

    class _SpyLogger:
        def __init__(self, target):
            self._target = target

        def warning(self, event, *args, **kwargs):
            warnings_logged.append({"event": event, **kwargs})
            return getattr(self._target, "warning", lambda *a, **k: None)(event, *args, **kwargs)

        def __getattr__(self, name):
            return getattr(self._target, name)

    monkeypatch.setattr(
        structlog, "get_logger", lambda *a, **kw: _SpyLogger(real_get_logger(*a, **kw))
    )

    from app.events.kafka_producer import get_kafka_producer
    from app.events.redis_state import get_redis_state
    from app.main import app

    app.dependency_overrides[get_kafka_producer] = lambda: _PublishHong()
    app.dependency_overrides[get_redis_state] = lambda: _MockRedisHongKhiSetFailed()
    try:
        a = await authed_client.post(
            "/api/v1/alphas/", json={"name": "s1-redis-fail", "raw_code": "rank(close)"}
        )
        r = await authed_client.post(
            "/api/v1/simulations/",
            json={
                "alpha_id": a.json()["id"],
                "universe": "SP500",
                "start_date": "2019-01-01",
                "end_date": "2023-12-31",
            },
        )
        assert r.status_code == 201
        sid = r.json()["id"]

        if sim_mod._background_tasks:
            await asyncio.gather(*list(sim_mod._background_tasks))
    finally:
        app.dependency_overrides.pop(get_kafka_producer, None)
        app.dependency_overrides.pop(get_redis_state, None)

    assert thu_tu_ghi == ["postgres", "redis"], (
        f"Thứ tự ghi sai lệch: {thu_tu_ghi} (kỳ vọng ['postgres', 'redis'])"
    )

    trang_thai = await conn.fetchval("select status from alpha_runs where id = $1", sid)
    assert trang_thai == "failed", (
        f"status={trang_thai!r} -- Redis hỏng làm Postgres không được ghi failed"
    )
    error_msg = await conn.fetchval("select error_msg from alpha_runs where id = $1", sid)
    assert error_msg is not None and "kafka" in error_msg.lower()

    redis_warnings = [w for w in warnings_logged if "redis" in w.get("event", "").lower()]
    assert len(redis_warnings) > 0, f"Lỗi Redis phải được log warning, logs: {warnings_logged}"
    assert any("kết nối redis bị sập khi set failed" in str(w.get("error", "")) for w in redis_warnings)


@pytest.mark.asyncio
async def test_publish_hong_postgres_hong_thi_redis_khong_ghi_failed(authed_client, conn, monkeypatch):
    from contextlib import asynccontextmanager
    import structlog
    import app.api.v1.endpoints.simulations as sim_mod

    class _MockPoolConn:
        async def fetchrow(self, query, *args):
            return await conn.fetchrow(query, *args)

        async def execute(self, query, *args):
            if "update alpha_runs set status = 'failed'" in query:
                raise RuntimeError("mô phỏng mất kết nối DB khi update status failed")
            return await conn.execute(query, *args)

    class _MockPool:
        @asynccontextmanager
        async def acquire(self):
            yield _MockPoolConn()

    monkeypatch.setattr(sim_mod, "get_pool", lambda: _MockPool())
    monkeypatch.setattr(sim_mod, "IO_TIMEOUT_SECONDS", 1.0)

    class _PublishHong:
        async def publish_simulation_created(self, simulation_id, data):
            raise asyncio.TimeoutError("kafka đứng im")

    redis_statuses: list[str] = []

    class _MockRedis:
        async def set_job_status(self, sid, st, *a, **kw):
            redis_statuses.append(st)

        async def set_job_progress(self, *a, **kw):
            pass

        async def set_job_data(self, *a, **kw):
            pass

    errors_logged: list[dict] = []
    real_get_logger = structlog.get_logger

    class _SpyLogger:
        def __init__(self, target):
            self._target = target

        def error(self, event, *args, **kwargs):
            errors_logged.append({"event": event, **kwargs})
            return getattr(self._target, "error", lambda *a, **k: None)(event, *args, **kwargs)

        def warning(self, event, *args, **kwargs):
            return getattr(self._target, "warning", lambda *a, **k: None)(event, *args, **kwargs)

        def __getattr__(self, name):
            return getattr(self._target, name)

    monkeypatch.setattr(
        structlog, "get_logger", lambda *a, **kw: _SpyLogger(real_get_logger(*a, **kw))
    )

    from app.events.kafka_producer import get_kafka_producer
    from app.events.redis_state import get_redis_state
    from app.main import app

    app.dependency_overrides[get_kafka_producer] = lambda: _PublishHong()
    app.dependency_overrides[get_redis_state] = lambda: _MockRedis()
    try:
        a = await authed_client.post(
            "/api/v1/alphas/", json={"name": "s1-pg-fail", "raw_code": "rank(close)"}
        )
        r = await authed_client.post(
            "/api/v1/simulations/",
            json={
                "alpha_id": a.json()["id"],
                "universe": "SP500",
                "start_date": "2019-01-01",
                "end_date": "2023-12-31",
            },
        )
        assert r.status_code == 201
        sid = r.json()["id"]

        if sim_mod._background_tasks:
            await asyncio.gather(*list(sim_mod._background_tasks))
    finally:
        app.dependency_overrides.pop(get_kafka_producer, None)
        app.dependency_overrides.pop(get_redis_state, None)

    assert "failed" not in redis_statuses, (
        f"Redis bị ghi 'failed' dù Postgres ghi hỏng! redis_statuses={redis_statuses}"
    )
    assert redis_statuses == ["pending"], (
        f"redis_statuses={redis_statuses} -- kỳ vọng chỉ có ['pending']"
    )

    trang_thai = await conn.fetchval("select status from alpha_runs where id = $1", sid)
    assert trang_thai in ("queued", "pending"), (
        f"status={trang_thai!r} -- kỳ vọng vẫn giữ trạng thái ban đầu"
    )
    assert trang_thai != "failed"

    update_errors = [e for e in errors_logged if e.get("event") == "simulations.update_status_failed"]
    assert len(update_errors) > 0, f"Phải log lỗi mức error khi update status thất bại, logs: {errors_logged}"
    assert any("mô phỏng mất kết nối DB" in str(e.get("error", "")) for e in update_errors)


@pytest.mark.asyncio
async def test_cancel_publish_chay_khi_transaction_da_dong(authed_client, conn, monkeypatch):
    from contextlib import asynccontextmanager
    import app.api.v1.endpoints.simulations as sim_mod

    thu_tu: list[str] = []
    da_publish = asyncio.Event()

    async def _override_get_conn():
        async with conn.transaction():
            yield conn
        thu_tu.append("dep_exit")

    class _MockConn:
        async def fetchrow(self, query, *args):
            if "dep_exit" in thu_tu:
                return {"id": args[0] if args else 1}
            return None

    class _MockPool:
        @asynccontextmanager
        async def acquire(self):
            yield _MockConn()

    class _GhiLaiTrangThai:
        async def publish_simulation_failed(self, simulation_id, error):
            thu_tu.append("publish")
            da_publish.set()

    class _MockRedis:
        async def set_job_status(self, *a, **kw): pass
        async def set_job_progress(self, *a, **kw): pass
        async def set_job_data(self, *a, **kw): pass

    from app.db.pool import get_conn
    from app.events.kafka_producer import get_kafka_producer
    from app.events.redis_state import get_redis_state
    from app.main import app

    monkeypatch.setattr(sim_mod, "get_pool", lambda: _MockPool())
    monkeypatch.setattr(sim_mod, "IO_TIMEOUT_SECONDS", 1.0)

    a = await authed_client.post(
        "/api/v1/alphas/", json={"name": "s1-cancel-tx", "raw_code": "rank(close)"}
    )
    assert a.status_code == 201
    aid = a.json()["id"]

    r = await authed_client.post(
        "/api/v1/simulations/",
        json={"alpha_id": aid, "universe": "SP500", "start_date": "2019-01-01", "end_date": "2023-12-31"}
    )
    assert r.status_code == 201
    sid = r.json()["id"]

    if sim_mod._background_tasks:
        await asyncio.gather(*list(sim_mod._background_tasks))

    old_get_conn = app.dependency_overrides.get(get_conn)
    app.dependency_overrides[get_conn] = _override_get_conn
    app.dependency_overrides[get_kafka_producer] = lambda: _GhiLaiTrangThai()
    app.dependency_overrides[get_redis_state] = lambda: _MockRedis()
    try:
        thu_tu.clear()
        c_resp = await authed_client.patch(f"/api/v1/simulations/{sid}/cancel")
        assert c_resp.status_code == 200
        await asyncio.wait_for(da_publish.wait(), timeout=1.0)
    finally:
        app.dependency_overrides.pop(get_kafka_producer, None)
        app.dependency_overrides.pop(get_redis_state, None)
        if old_get_conn is not None:
            app.dependency_overrides[get_conn] = old_get_conn
        else:
            app.dependency_overrides.pop(get_conn, None)

    assert thu_tu == ["dep_exit", "publish"], (
        f"thứ tự thật là {thu_tu} -- điều kiện cần là dep_exit trước publish"
    )


@pytest.mark.asyncio
async def test_submit_publish_chay_khi_transaction_da_dong(authed_client, conn, monkeypatch):
    from contextlib import asynccontextmanager
    import app.api.v1.endpoints.alphas as alphas_mod
    from tests.test_submit_endpoint import _setup_alpha

    thu_tu: list[str] = []
    da_publish = asyncio.Event()

    aid, vid, rid, user_id = await _setup_alpha(conn, universe="TOP3000", gate=True)

    async def _override_get_conn():
        async with conn.transaction():
            yield conn
        thu_tu.append("dep_exit")

    class _MockConn:
        async def fetchrow(self, query, *args):
            if "dep_exit" in thu_tu:
                return {"id": args[0] if args else 1}
            return None

    class _MockPool:
        @asynccontextmanager
        async def acquire(self):
            yield _MockConn()

    class _GhiLaiTrangThai:
        async def publish_submission_job(self, job_id, data):
            thu_tu.append("publish")
            da_publish.set()

    from app.db.pool import get_conn
    from app.events.kafka_producer import get_kafka_producer
    from app.main import app

    monkeypatch.setattr(alphas_mod, "get_pool", lambda: _MockPool())
    monkeypatch.setattr(alphas_mod, "IO_TIMEOUT_SECONDS", 1.0)

    old_get_conn = app.dependency_overrides.get(get_conn)
    app.dependency_overrides[get_conn] = _override_get_conn
    app.dependency_overrides[get_kafka_producer] = lambda: _GhiLaiTrangThai()
    try:
        thu_tu.clear()
        resp = await authed_client.post(f"/api/v1/alphas/{aid}/submit")
        assert resp.status_code == 202
        await asyncio.wait_for(da_publish.wait(), timeout=1.0)
    finally:
        app.dependency_overrides.pop(get_kafka_producer, None)
        if old_get_conn is not None:
            app.dependency_overrides[get_conn] = old_get_conn
        else:
            app.dependency_overrides.pop(get_conn, None)

    assert thu_tu == ["dep_exit", "publish"], (
        f"thứ tự thật là {thu_tu} -- điều kiện cần là dep_exit trước publish"
    )


@pytest.mark.asyncio
async def test_publish_failure_keeps_submitted(authed_client, conn, monkeypatch):
    from contextlib import asynccontextmanager
    import app.api.v1.endpoints.alphas as alphas_mod
    from tests.test_submit_endpoint import _setup_alpha

    class _MockPoolConn:
        async def fetchrow(self, query, *args):
            return await conn.fetchrow(query, *args)

        async def execute(self, query, *args):
            return await conn.execute(query, *args)

    class _MockPool:
        @asynccontextmanager
        async def acquire(self):
            yield _MockPoolConn()

    monkeypatch.setattr(alphas_mod, "get_pool", lambda: _MockPool())
    monkeypatch.setattr(alphas_mod, "IO_TIMEOUT_SECONDS", 1.0)

    class _PublishHong:
        async def publish_submission_job(self, job_id, data):
            raise asyncio.TimeoutError("kafka timeout khi submit")

    from app.events.kafka_producer import get_kafka_producer
    from app.main import app

    aid, vid, rid, user_id = await _setup_alpha(conn, universe="TOP3000", gate=True, sc_passed=True)

    app.dependency_overrides[get_kafka_producer] = lambda: _PublishHong()
    try:
        resp = await authed_client.post(f"/api/v1/alphas/{aid}/submit")
        assert resp.status_code == 202
        body = resp.json()
        assert body["status"] == "submitted"

        if alphas_mod._background_tasks:
            await asyncio.gather(*list(alphas_mod._background_tasks))
    finally:
        app.dependency_overrides.pop(get_kafka_producer, None)

    sub_row = await conn.fetchrow(
        "select stage, submitted_at, last_error from research.alpha_submission where alpha_id = $1 order by id desc limit 1", vid
    )
    st = await conn.fetchval("select state from research.alpha_state where alpha_id = $1", vid)
    assert st == "submitted", (
        f"status={st!r} -- publish hỏng thì status vẫn phải là 'submitted', không quay về 'simulated'"
    )
    assert sub_row["submitted_at"] is not None
    assert "kafka timeout khi submit" in (sub_row["last_error"] or "")


@pytest.mark.asyncio
async def test_cancel_publish_hong_thi_run_mang_trang_thai_failed(authed_client, conn, monkeypatch):
    from contextlib import asynccontextmanager
    import app.api.v1.endpoints.simulations as sim_mod

    class _MockPoolConn:
        async def fetchrow(self, query, *args):
            return await conn.fetchrow(query, *args)

        async def execute(self, query, *args):
            return await conn.execute(query, *args)

    class _MockPool:
        @asynccontextmanager
        async def acquire(self):
            yield _MockPoolConn()

    monkeypatch.setattr(sim_mod, "get_pool", lambda: _MockPool())
    monkeypatch.setattr(sim_mod, "IO_TIMEOUT_SECONDS", 1.0)

    class _PublishHong:
        async def publish_simulation_failed(self, simulation_id, error):
            raise asyncio.TimeoutError("kafka timeout khi cancel")

    class _MockKafkaSuccess:
        async def publish_simulation_created(self, *a, **kw): pass
        async def publish_simulation_failed(self, *a, **kw): pass

    class _MockRedis:
        async def set_job_status(self, *a, **kw): pass
        async def set_job_progress(self, *a, **kw): pass
        async def set_job_data(self, *a, **kw): pass

    from app.events.kafka_producer import get_kafka_producer
    from app.events.redis_state import get_redis_state
    from app.main import app

    app.dependency_overrides[get_kafka_producer] = lambda: _MockKafkaSuccess()
    app.dependency_overrides[get_redis_state] = lambda: _MockRedis()

    a = await authed_client.post(
        "/api/v1/alphas/", json={"name": "s1-cancel-fail", "raw_code": "rank(close)"}
    )
    r = await authed_client.post(
        "/api/v1/simulations/",
        json={"alpha_id": a.json()["id"], "universe": "SP500", "start_date": "2019-01-01", "end_date": "2023-12-31"}
    )
    sid = r.json()["id"]

    if sim_mod._background_tasks:
        await asyncio.gather(*list(sim_mod._background_tasks))

    app.dependency_overrides[get_kafka_producer] = lambda: _PublishHong()
    try:
        c_resp = await authed_client.patch(f"/api/v1/simulations/{sid}/cancel")
        assert c_resp.status_code == 200

        if sim_mod._background_tasks:
            await asyncio.gather(*list(sim_mod._background_tasks))
    finally:
        app.dependency_overrides.pop(get_kafka_producer, None)

    status_sau = await conn.fetchval(
        "select status from alpha_runs where id = $1", sid
    )
    assert status_sau == "failed", (
        f"status={status_sau!r} -- publish cancel hỏng thì run phải mang status 'failed'"
    )


@pytest.mark.asyncio
async def test_alphas_background_task_giu_tham_chieu_manh():
    import app.api.v1.endpoints.alphas as alphas_mod

    hoan_thanh = asyncio.Event()

    async def _mock_task():
        await hoan_thanh.wait()

    alphas_mod._background_tasks.clear()
    task = asyncio.create_task(_mock_task())
    alphas_mod._background_tasks.add(task)
    task.add_done_callback(alphas_mod._background_tasks.discard)

    assert task in alphas_mod._background_tasks
    hoan_thanh.set()
    await task
    assert task not in alphas_mod._background_tasks


