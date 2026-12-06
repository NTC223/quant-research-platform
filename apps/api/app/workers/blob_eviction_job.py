"""Rút blob JSONB lớn khỏi backtest_info của run rác, GIỮ NGUYÊN dòng.

Khác archival_partition_job.py: file kia DROP cả partition (DDL, mức partition);
file này set NULL các cột blob lớn (DML, mức dòng). backtest_info không PARTITION BY nên
job kia với không tới nó -- xem spec 2026-09-03-alpha-pool-runtime-b2a §2.3.

Vì sao giữ dòng thay vì xoá: backtest_info.id được alpha_health và chính
backtest_info tham chiếu qua run_id với ON DELETE RESTRICT; xoá dòng là vỡ FK.
Rút blob giữ nguyên PK/UNIQUE/FK, chỉ khối lượng ra đi.

Vì sao GIỮ daily_returns (spec 2026-10-27-os-gate-onc-trials §7):
Xoá daily_returns của run manual cũ làm họ phép thử co lại ngầm, trái với
"the counter of trials cannot be turned back" của DSR (López de Prado & Lewis 2019).
Ngoài ra submitted_run_id của mọi version đã submit đều cần daily_returns cho
kiểm tương quan chặng 1 (load_self_correlation_pool trong pnl.py). Do đó job này
thôi xoá daily_returns, chỉ rút equity_curve và positions.

Spec §2.3 đòi export các cột blob này sang Iceberg TRƯỚC KHI set NULL (không phải xoá bỏ
thẳng) -- tái dùng ArchiveSink/ICEBERG_TABLE_MAP của archival_partition_job.py, không
viết archiver riêng. Thứ tự export-rồi-NULL là cố ý: nếu export lỗi, exception văng ra
TRƯỚC UPDATE, dữ liệu vẫn còn nguyên trong Postgres -- không có chỗ nào mất dữ liệu nếu
job crash giữa chừng.

Cách chạy:
    python -m app.workers.blob_eviction_job --older-than-days 90 [--dry-run]
"""
from __future__ import annotations

import argparse
import asyncio
from collections import defaultdict
from dataclasses import dataclass
import json

import structlog

from app.core.config import get_settings
from app.workers.archival_partition_job import ArchiveSink, IcebergRestArchiveSink

logger = structlog.get_logger()

BLOB_COLUMNS = ("positions",)

_ICEBERG_PARENT = "backtest_blobs"

_SELECT_SQL = """
    SELECT rr.run_id, rr.positions, ar.created_at
      FROM research.run_result rr
      JOIN research.alpha_runs ar ON ar.id = rr.run_id
     WHERE ar.trigger_type = 'manual'
       AND ar.created_at < NOW() - ($1 || ' days')::interval
       AND rr.positions IS NOT NULL
     ORDER BY ar.created_at
     LIMIT $2
"""

_UPDATE_SQL = """
    UPDATE research.run_result
       SET positions = NULL
     WHERE run_id = ANY($1::bigint[])
"""

_EXPORT_COLUMNS = ("run_id", "positions", "created_at")


@dataclass
class EvictionResult:
    rows_scanned: int
    rows_evicted: int
    bytes_freed: int
    dry_run: bool


def _export_to_iceberg(sink: ArchiveSink, rows: list) -> int:
    buckets: dict[tuple[int, int], list[tuple]] = defaultdict(list)
    for row in rows:
        created_at = row["created_at"]
        exported = tuple(
            json.dumps(row[col]) if col in BLOB_COLUMNS and row[col] is not None else row[col]
            for col in _EXPORT_COLUMNS
        )
        buckets[(created_at.year, created_at.month)].append(exported)

    bytes_written = 0
    for (year, month), bucket_rows in buckets.items():
        bytes_written += sink.write(_ICEBERG_PARENT, bucket_rows, list(_EXPORT_COLUMNS), year, month)
    return bytes_written


async def evict_blobs(
    conn, older_than_days: int, batch: int, dry_run: bool, sink: ArchiveSink | None = None
) -> EvictionResult:
    rows = await conn.fetch(_SELECT_SQL, str(older_than_days), batch)
    bytes_freed = sum(len(str(row[col] or "")) for row in rows for col in BLOB_COLUMNS)

    if dry_run:
        logger.info("blob_eviction.dry_run", rows_scanned=len(rows), bytes_would_free=bytes_freed)
        return EvictionResult(len(rows), 0, bytes_freed, True)

    if rows:
        if sink is None:
            settings = get_settings()
            sink = IcebergRestArchiveSink(
                endpoint=settings.iceberg_rest_url,
                token=settings.iceberg_rest_token,
            )
        _export_to_iceberg(sink, rows)
        await conn.execute(_UPDATE_SQL, [row.get("run_id") or row["id"] for row in rows])

    logger.info("blob_eviction.done", rows_evicted=len(rows), bytes_freed=bytes_freed)
    return EvictionResult(len(rows), len(rows), bytes_freed, False)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--older-than-days", type=int, required=True)
    parser.add_argument("--batch", type=int, default=500)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    from app.db.pool import get_conn

    async def _run() -> None:
        async with get_conn() as conn:
            result = await evict_blobs(conn, args.older_than_days, args.batch, args.dry_run)
            print(result)

    asyncio.run(_run())


if __name__ == "__main__":
    main()
