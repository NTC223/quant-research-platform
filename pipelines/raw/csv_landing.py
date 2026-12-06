from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

SUCCESS_NAME = "_SUCCESS.json"
META_SUFFIX = ".meta.json"
CSV_SUFFIX = ".csv"

_LANDING_PATH = re.compile(r"/dt=(?P<run_date>\d{4}-\d{2}-\d{2})/(?:slot=(?P<slot_id>[^/]+)/)?(?P<mode>[a-z_]+)/(?P<name>[^/]+)$")


@dataclass(frozen=True)
class LandingObject:
    path: str
    run_date: str
    mode: str
    name: str
    slot_id: str = "manual"


@dataclass(frozen=True)
class CsvFile:
    path: str
    requested_at: str
    row_count: int
    header: list[str]


def parse_landing_path(path: str) -> LandingObject | None:
    match = _LANDING_PATH.search(path)
    if not match:
        return None
    slot_id = match.group("slot_id") or "manual"
    return LandingObject(
        path=path,
        run_date=match.group("run_date"),
        mode=match.group("mode"),
        name=match.group("name"),
        slot_id=slot_id,
    )


def _objects(paths: list[str]) -> list[LandingObject]:
    return [parsed for parsed in (parse_landing_path(path) for path in paths) if parsed is not None]


def success_times(mtimes: dict[str, int]) -> dict[tuple[str, str, str], int]:
    return {
        (item.run_date, item.slot_id, item.mode): mtimes[item.path]
        for item in _objects(list(mtimes))
        if item.name == SUCCESS_NAME
    }


def meta_paths_for(paths: list[str], pair: tuple[str, str, str]) -> list[str]:
    return sorted(
        item.path for item in _objects(paths)
        if (item.run_date, item.slot_id, item.mode) == pair and item.name.endswith(META_SUFFIX)
    )


def select_csv_files(
    paths: list[str], metas: dict[str, dict[str, Any]], pair: tuple[str, str, str]
) -> tuple[list[CsvFile], list[str]]:
    files: list[CsvFile] = []
    warnings: list[str] = []
    for item in sorted(_objects(paths), key=lambda obj: obj.path):
        if (item.run_date, item.slot_id, item.mode) != pair or not item.name.endswith(CSV_SUFFIX):
            continue
        meta_path = item.path[: -len(CSV_SUFFIX)] + META_SUFFIX
        meta = metas.get(meta_path)
        if meta is None:
            warnings.append(f"csv without meta skipped: {item.path}")
            continue
        files.append(
            CsvFile(
                path=item.path,
                requested_at=str(meta["requested_at"]),
                row_count=int(meta["row_count"]),
                header=list(meta["header"]),
            )
        )
    return files, warnings


def csv_source_columns(contract: dict[str, Any]) -> list[str]:
    return [
        column["source"]
        for column in contract.get("columns", [])
        if "source" in column and not str(column["source"]).startswith("@")
    ]


def check_header(header: list[str], required: list[str]) -> tuple[list[str], list[str]]:
    missing = [name for name in required if name not in header]
    extra = [name for name in header if name not in required]
    return missing, extra


def expected_rows(files: list[CsvFile]) -> int:
    return sum(item.row_count for item in files)
