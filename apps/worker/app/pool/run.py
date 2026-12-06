"""CLI entrypoint cho pool runtime. Airflow gọi qua BashOperator.

Exit code LÀ tín hiệu pass/fail cho Airflow -- đó là lý do chọn BashOperator/CLI
thay vì Kafka: đồng bộ, không cần vòng poll, không chiếm hàng đợi simulate.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import sys

from app.config import settings
from app.db.pool import SEARCH_PATH, create_pool, get_conn, set_pool
from app.pool.runner import run_pool


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--logical-date", required=True, type=dt.date.fromisoformat)
    parser.add_argument("--data-build-id", required=True)
    args = parser.parse_args()

    async def _run() -> int:
        pool = await create_pool(settings.database_url, SEARCH_PATH)
        set_pool(pool)
        try:
            async with get_conn() as conn:
                summary = await run_pool(conn, args.logical_date, args.data_build_id)
        finally:
            await pool.close()
        print(summary)
        return 1 if summary.alphas_failed else 0

    sys.exit(asyncio.run(_run()))


if __name__ == "__main__":
    main()
