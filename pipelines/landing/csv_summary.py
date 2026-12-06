from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass, field


@dataclass(frozen=True)
class CsvSummary:
    row_count: int
    header: list[str]
    content_sha256: str
    content_bytes: int
    last_row: dict[str, str] = field(default_factory=dict)
    grouped: bool | None = None


def _hash_file(path: str) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with open(path, "rb") as file:
        while chunk := file.read(1 << 20):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def summarize_csv(path: str, group_column: str | None = None) -> CsvSummary:
    sha256, size = _hash_file(path)
    row_count = 0
    last_row: list[str] = []
    grouped: bool | None = None if group_column is None else True
    seen_groups: set[str] = set()
    current_group: str | None = None
    with open(path, "r", encoding="utf-8", newline="") as file:
        reader = csv.reader(file)
        header = next(reader, [])
        group_index: int | None = None
        if group_column is not None:
            if group_column not in header:
                raise ValueError(f"group column {group_column!r} is not in the CSV header {header[:8]}")
            group_index = header.index(group_column)
        for row in reader:
            if not row:
                continue
            row_count += 1
            last_row = row
            if group_index is not None and group_index < len(row):
                group = row[group_index]
                if group != current_group:
                    if group in seen_groups:
                        grouped = False
                    seen_groups.add(group)
                    current_group = group
    return CsvSummary(
        row_count=row_count,
        header=header,
        content_sha256=sha256,
        content_bytes=size,
        last_row=dict(zip(header, last_row)) if last_row else {},
        grouped=grouped,
    )
