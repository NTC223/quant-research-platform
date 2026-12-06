from contextlib import contextmanager
import time
from typing import Iterator
import warnings

import psycopg2


class TableLockTimeout(Exception):
    def __init__(self, table_fqn: str):
        super().__init__(f"Timed out waiting for table lock on {table_fqn}")
        self.table_fqn = table_fqn


@contextmanager
def table_lock(
    dsn: str | None,
    table_fqn: str,
    timeout_s: int = 3600,
    poll_s: float = 5.0,
) -> Iterator[None]:
    if dsn is None:
        warnings.warn(f"No DSN provided for table_lock on {table_fqn}; proceeding without lock")
        print(f"warning: RAW_LOCK_DSN not configured, skipping table lock for {table_fqn}")
        yield
        return

    max_attempts = 3
    delays = [2.0, 4.0]
    conn = None
    for attempt in range(max_attempts):
        try:
            conn = psycopg2.connect(dsn)
            break
        except psycopg2.OperationalError:
            if attempt == max_attempts - 1:
                raise
            sleep_s = delays[attempt] if attempt < len(delays) else delays[-1]
            time.sleep(sleep_s)
    conn.autocommit = True
    cur = conn.cursor()
    try:
        cur.execute("SELECT hashtextextended(%s, 0)", (table_fqn,))
        lock_id = cur.fetchone()[0]

        start_time = time.monotonic()
        deadline = start_time + timeout_s
        acquired = False

        while True:
            cur.execute("SELECT pg_try_advisory_lock(%s)", (lock_id,))
            if cur.fetchone()[0]:
                acquired = True
                break

            now = time.monotonic()
            if now >= deadline:
                break

            sleep_duration = min(poll_s, max(0.01, deadline - now))
            time.sleep(sleep_duration)

        if not acquired:
            raise TableLockTimeout(table_fqn)

        try:
            yield
        finally:
            try:
                cur.execute("SELECT pg_advisory_unlock(%s)", (lock_id,))
            except Exception:
                pass
    finally:
        try:
            cur.close()
        except Exception:
            pass
        try:
            conn.close()
        except Exception:
            pass
