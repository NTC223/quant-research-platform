"""Archival job cho expired PG partitions.

Flow:
    1. Đọc detached partition (đã được DETACH bởi maintain_partitions.sh).
    2. COPY rows sang staging area Parquet trên S3/MinIO (hoặc Iceberg).
    3. Verify số row khớp.
    4. DROP partition sau khi export thành công.

Cách chạy (CLI):
    python archival_partition_job.py --partition <schema.table_y2026m01> \\
                                    --parent <table> \\
                                    [--dry-run]

Iceberg adapter được abstract qua ArchiveSink interface, mặc định
dùng IcebergRestCatalogSink (ghi qua Iceberg REST).
"""
from __future__ import annotations

import argparse
import logging
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass

import psycopg
import structlog

from app.core.config import get_settings

logger = structlog.get_logger()
settings = get_settings()


@dataclass
class ArchiveResult:
    partition: str
    parent_table: str
    rows_exported: int
    bytes_exported: int
    duration_seconds: float
    ice_table: str
    drop_status: str


class ArchiveSink(ABC):
    @abstractmethod
    def table_name(self, parent: str, year: int, month: int) -> str:
        ...

    @abstractmethod
    def write(
        self,
        parent_table: str,
        rows: list[tuple],
        columns: list[str],
        year: int,
        month: int,
    ) -> int:
        ...


class IcebergRestArchiveSink(ArchiveSink):
    ICEBERG_TABLE_MAP: dict[str, str] = {
        "alpha_tracking": "curated.fact_alpha_tracking_ts",
        "alpha_ranking":  "curated.fact_alpha_ranking_ts",
        "backtest_blobs": "curated.fact_backtest_blob_archive",
    }

    def __init__(self, endpoint: str, token: str):
        self.endpoint = endpoint.rstrip("/")
        self.token = token

    def table_name(self, parent: str, year: int, month: int) -> str:
        if parent not in self.ICEBERG_TABLE_MAP:
            raise ValueError(f"No Iceberg mapping for parent '{parent}'")
        return self.ICEBERG_TABLE_MAP[parent]

    def write(
        self,
        parent_table: str,
        rows: list[tuple],
        columns: list[str],
        year: int,
        month: int,
    ) -> int:
        try:
            from pyiceberg.catalog import load_catalog
        except ImportError:
            logger.warning(
                "pyiceberg not installed, falling back to file-based Parquet export"
            )
            return self._fallback_parquet(parent_table, rows, columns, year, month)

        catalog = load_catalog(
            "rest",
            **{
                "type": "rest",
                "uri": f"{self.endpoint}/catalog",
                "token": self.token,
            },
        )

        ice_table_name = self.table_name(parent_table, year, month)
        try:
            table = catalog.load_table(ice_table_name)
        except Exception:
            logger.info("iceberg.table_create", name=ice_table_name)
            table = catalog.create_table(
                ice_table_name,
                schema=_build_iceberg_schema(parent_table, columns),
                partition_spec=_build_partition_spec(parent_table),
            )

        import pyarrow as pa
        record_batch = pa.RecordBatch.from_pydict(
            dict(zip(columns, zip(*rows))) if rows else {c: [] for c in columns}
        )
        table.append(record_batch)
        logger.info(
            "iceberg.append_done",
            table=ice_table_name,
            rows=len(rows),
        )
        return sum(len(str(r)) for r in rows) if rows else 0

    def _fallback_parquet(
        self,
        parent_table: str,
        rows: list[tuple],
        columns: list[str],
        year: int,
        month: int,
    ) -> int:
        import pyarrow as pa
        import pyarrow.parquet as pq
        from minio import Minio

        client = Minio(
            settings.s3_endpoint,
            access_key=settings.s3_access_key,
            secret_key=settings.s3_secret_key,
            secure=settings.s3_secure,
        )
        bucket = "alpha-archive"
        object_name = (
            f"{parent_table}/year={year}/month={month:02d}/data.parquet"
        )

        if not rows:
            logger.info("parquet.skip_empty", object=object_name)
            return 0

        table_arrow = pa.Table.from_pydict(
            dict(zip(columns, zip(*rows)))
        )
        local_path = f"/tmp/{parent_table}_{year}_{month:02d}.parquet"
        pq.write_table(table_arrow, local_path)

        if not client.bucket_exists(bucket):
            client.make_bucket(bucket)
        client.fput_object(bucket, object_name, local_path)
        os.remove(local_path)

        size = sum(pq.read_metadata(local_path).row_group(0).total_byte_size for _ in [None]) if os.path.exists(local_path) else 0
        logger.info("parquet.uploaded", object=object_name, rows=len(rows))
        return size


def _build_iceberg_schema(parent_table: str, columns: list[str]):
    from pyiceberg.schema import Schema
    from pyiceberg.types import (
        DateType,
        TimestampType,
        DoubleType,
        LongType,
        StringType,
        NestedField,
    )

    type_map = {
        "id": LongType(),
        "run_id": LongType(),
        "alpha_id": LongType(),
        "cpu_usage_pct": DoubleType(),
        "ram_usage_mb": DoubleType(),
        "recorded_at": TimestampType(),
        "datetime": TimestampType(),
        "created_at": TimestampType(),
        "updated_at": TimestampType(),
        "trade_date": DateType(),
        "session_d": DateType(),
        "rank_score": DoubleType(),
        "backfilled_days": LongType(),
        "daily_pnl": DoubleType(),
    }

    fields = [
        NestedField(field_id=i + 1, name=col, field_type=type_map.get(col, StringType()), required=False)
        for i, col in enumerate(columns)
    ]
    return Schema(*fields)


def _build_partition_spec(parent_table: str):
    from pyiceberg.partitioning import PartitionSpec, PartitionField
    from pyiceberg.transforms import IdentityTransform
    from pyiceberg.types import TimestampType

    time_col = {
        "alpha_tracking": "trade_date",
        "alpha_ranking": "session_d",
    }.get(parent_table, "datetime")

    return PartitionSpec(PartitionField(source_id=0, field_id=1000, name=f"{time_col}_day",
                                        transform=IdentityTransform()))


def _parse_partition_name(partition: str) -> tuple[str, int, int]:
    bare = partition.split(".")[-1]
    import re
    m = re.search(r"_(y\d{4}m\d{2})$", bare)
    if not m:
        raise ValueError(f"Cannot parse month/year from partition name: {partition}")
    suffix = m.group(1)
    year = int(suffix[1:5])
    month = int(suffix[6:8])
    return bare[: -len(suffix) - 1], year, month


def archive_partition(
    partition: str,
    *,
    sink: ArchiveSink | None = None,
    drop_after_export: bool = False,
    dsn: str | None = None,
) -> ArchiveResult:
    import time

    started = time.monotonic()
    parent_table, year, month = _parse_partition_name(partition)

    if sink is None:
        sink = IcebergRestArchiveSink(
            endpoint=settings.iceberg_rest_url,
            token=settings.iceberg_rest_token,
        )

    ice_table = sink.table_name(parent_table, year, month)

    dsn = dsn or settings.database_url_sync
    logger.info(
        "archive.start",
        partition=partition,
        parent=parent_table,
        target=ice_table,
    )

    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) FROM {partition}")
            expected_rows = cur.fetchone()[0]

            cur.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema || '.' || table_name = %s
                ORDER BY ordinal_position
                """,
                (partition,),
            )
            columns = [row[0] for row in cur.fetchall()]

            cur.execute(f"SELECT * FROM {partition}")
            rows = cur.fetchall()

    logger.info(
        "archive.read_done",
        partition=partition,
        expected=expected_rows,
        actual=len(rows),
        columns=len(columns),
    )

    if expected_rows != len(rows):
        raise RuntimeError(
            f"Row count mismatch: COUNT={expected_rows} vs SELECT={len(rows)}"
        )

    bytes_written = sink.write(parent_table, rows, columns, year, month)

    drop_status = "kept"
    if drop_after_export:
        with psycopg.connect(dsn) as conn:
            with conn.cursor() as cur:
                cur.execute(f"DROP TABLE {partition}")
            conn.commit()
        drop_status = "dropped"
        logger.info("archive.dropped", partition=partition)

    duration = time.monotonic() - started
    result = ArchiveResult(
        partition=partition,
        parent_table=parent_table,
        rows_exported=len(rows),
        bytes_exported=bytes_written,
        duration_seconds=duration,
        ice_table=ice_table,
        drop_status=drop_status,
    )
    logger.info("archive.done", **result.__dict__)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--partition", required=True,
                        help="Tên partition đầy đủ, vd research.alpha_health_y2026m01")
    parser.add_argument("--parent", required=False,
                        help="Parent table name (sẽ được parse từ --partition nếu bỏ trống)")
    parser.add_argument("--drop", action="store_true",
                        help="DROP partition sau khi export thành công")
    parser.add_argument("--dry-run", action="store_true",
                        help="Chỉ log, không ghi Iceberg/DROP")
    args = parser.parse_args()

    logging.basicConfig(
        level=getattr(logging, settings.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    if args.dry_run:
        parent, year, month = _parse_partition_name(args.partition)
        print(
            f"[DRY-RUN] Would archive {args.partition} "
            f"(parent={parent}, period={year}-{month:02d})"
        )
        return 0

    result = archive_partition(args.partition, drop_after_export=args.drop)
    print(
        f"Archived {result.partition}: "
        f"{result.rows_exported} rows -> {result.ice_table} "
        f"({result.bytes_exported} bytes in {result.duration_seconds:.1f}s, "
        f"drop_status={result.drop_status})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
