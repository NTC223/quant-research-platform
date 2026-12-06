import multiprocessing
import os
from pathlib import Path
import threading
import time
import pytest
import psycopg2
import dotenv

from pipelines.raw.table_lock import table_lock, TableLockTimeout


def get_test_dsn() -> str:
    env_file = Path(".env")
    env = dotenv.dotenv_values(env_file) if env_file.exists() else {}
    user = os.getenv("POSTGRES_USER") or env.get("POSTGRES_USER", "alpha")
    password = os.getenv("POSTGRES_PASSWORD") or env.get("POSTGRES_PASSWORD", "alpha_password")
    db = os.getenv("POSTGRES_DB") or env.get("POSTGRES_DB", "alpha_app")
    host = os.getenv("POSTGRES_HOST") or "localhost"
    port = os.getenv("POSTGRES_PORT") or env.get("POSTGRES_PORT", "5432")
    return f"postgresql://{user}:{password}@{host}:{port}/{db}"


@pytest.fixture(scope="module")
def postgres_dsn():
    dsn = get_test_dsn()
    try:
        conn = psycopg2.connect(dsn, connect_timeout=2)
        conn.close()
    except Exception as exc:
        pytest.skip(f"Postgres not reachable ({exc}); skipping table_lock tests")
    return dsn


def test_import_exists():
    assert table_lock is not None, "table_lock is not implemented"
    assert TableLockTimeout is not None, "TableLockTimeout is not implemented"


def test_two_threads_same_table_serialized(postgres_dsn):
    table_fqn = "raw.test_table_serialized"
    events = []

    def worker1():
        with table_lock(postgres_dsn, table_fqn, timeout_s=5, poll_s=0.05):
            events.append(("w1_enter", time.monotonic()))
            time.sleep(0.3)
            events.append(("w1_exit", time.monotonic()))

    def worker2():
        time.sleep(0.05)
        with table_lock(postgres_dsn, table_fqn, timeout_s=5, poll_s=0.05):
            events.append(("w2_enter", time.monotonic()))
            events.append(("w2_exit", time.monotonic()))

    t1 = threading.Thread(target=worker1)
    t2 = threading.Thread(target=worker2)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    times = dict(events)
    assert times["w2_enter"] >= times["w1_exit"], (
        f"Worker 2 entered at {times['w2_enter']} before Worker 1 exited at {times['w1_exit']}"
    )


def test_two_threads_different_table_concurrent(postgres_dsn):
    table_a = "raw.test_table_diff_a"
    table_b = "raw.test_table_diff_b"

    t1_inside = threading.Event()
    t2_inside = threading.Event()
    t1_done = threading.Event()
    t2_done = threading.Event()

    def worker_a():
        with table_lock(postgres_dsn, table_a, timeout_s=5, poll_s=0.05):
            t1_inside.set()
            assert t2_inside.wait(timeout=2.0), "Worker 2 failed to enter while Worker 1 held lock A"
        t1_done.set()

    def worker_b():
        with table_lock(postgres_dsn, table_b, timeout_s=5, poll_s=0.05):
            t2_inside.set()
            assert t1_inside.wait(timeout=2.0), "Worker 1 failed to enter while Worker 2 held lock B"
        t2_done.set()

    ta = threading.Thread(target=worker_a)
    tb = threading.Thread(target=worker_b)
    ta.start()
    tb.start()
    ta.join(timeout=3.0)
    tb.join(timeout=3.0)

    assert t1_done.is_set() and t2_done.is_set(), "Threads did not complete concurrently"


def test_timeout_when_held(postgres_dsn):
    table_fqn = "raw.test_table_timeout"
    lock_held = threading.Event()
    release_event = threading.Event()

    def holder():
        with table_lock(postgres_dsn, table_fqn, timeout_s=5, poll_s=0.05):
            lock_held.set()
            release_event.wait(timeout=3.0)

    th = threading.Thread(target=holder)
    th.start()
    try:
        assert lock_held.wait(timeout=2.0), "Holder failed to acquire lock"
        t0 = time.monotonic()
        with pytest.raises(TableLockTimeout) as exc_info:
            with table_lock(postgres_dsn, table_fqn, timeout_s=1, poll_s=0.05):
                pass
        duration = time.monotonic() - t0
        assert 0.8 <= duration <= 2.5, f"Lock timeout waited {duration:.2f}s, expected ~1s"
        assert table_fqn in str(exc_info.value)
    finally:
        release_event.set()
        th.join(timeout=2.0)


def _subprocess_lock_target(dsn: str, table_fqn: str, started_event):
    with table_lock(dsn, table_fqn, timeout_s=5, poll_s=0.05):
        started_event.set()
        while True:
            time.sleep(0.1)


def test_subprocess_killed_releases_lock(postgres_dsn):
    table_fqn = "raw.test_table_subprocess_kill"
    started_event = multiprocessing.Event()

    proc = multiprocessing.Process(
        target=_subprocess_lock_target,
        args=(postgres_dsn, table_fqn, started_event),
    )
    proc.start()

    try:
        assert started_event.wait(timeout=3.0), "Subprocess did not start and acquire lock"
        with pytest.raises(TableLockTimeout):
            with table_lock(postgres_dsn, table_fqn, timeout_s=1, poll_s=0.05):
                pass

        proc.kill()
        proc.join(timeout=3.0)

        acquired = False
        with table_lock(postgres_dsn, table_fqn, timeout_s=5, poll_s=0.05):
            acquired = True
        assert acquired, "Failed to acquire lock after subprocess was killed"
    finally:
        if proc.is_alive():
            proc.kill()
            proc.join()


def test_table_lock_none_dsn_warns():
    ran = False
    with pytest.warns(UserWarning, match="No DSN provided"):
        with table_lock(None, "raw.test_no_dsn"):
            ran = True
    assert ran, "Context manager did not execute when dsn is None"


def test_connect_retries_then_raises(monkeypatch):
    from unittest.mock import MagicMock

    connect_calls = 0
    sleep_calls = []

    mock_conn = MagicMock()
    mock_cur = MagicMock()
    mock_cur.fetchone.side_effect = [(12345,), (True,)]
    mock_conn.cursor.return_value = mock_cur

    def fake_connect_2_fails(dsn):
        nonlocal connect_calls
        connect_calls += 1
        if connect_calls <= 2:
            raise psycopg2.OperationalError("temporary connection failure")
        return mock_conn

    monkeypatch.setattr(psycopg2, "connect", fake_connect_2_fails)
    monkeypatch.setattr(time, "sleep", lambda s: sleep_calls.append(s))

    entered = False
    with table_lock("postgresql://fake:5432/db", "raw.test_retry_table"):
        entered = True

    assert entered is True, "Phải vào khối khi kết nối thành công ở lần 3"
    assert connect_calls == 3, f"Kỳ vọng connect 3 lần, thực tế {connect_calls}"
    assert sleep_calls[:2] == [2.0, 4.0], f"Kỳ vọng sleep [2.0, 4.0], thực tế {sleep_calls}"

    connect_calls = 0
    sleep_calls.clear()

    def fake_connect_all_fails(dsn):
        nonlocal connect_calls
        connect_calls += 1
        raise psycopg2.OperationalError("fatal connection failure")

    monkeypatch.setattr(psycopg2, "connect", fake_connect_all_fails)

    with pytest.raises(psycopg2.OperationalError):
        with table_lock("postgresql://fake:5432/db", "raw.test_retry_table"):
            pass

    assert connect_calls == 3, f"Kỳ vọng connect đúng 3 lần rồi ném, thực tế {connect_calls}"

