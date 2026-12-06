from __future__ import annotations

from dataclasses import dataclass
from typing import Any

WINDOWS = ("price", "filing", "fundamentals")


@dataclass(frozen=True)
class ResolveSpec:
    source_table: tuple[str, ...]
    date_column: str
    window: str

    def __init__(self, source_table: str | list[str] | tuple[str, ...], date_column: str, window: str):
        if isinstance(source_table, str):
            tables = (source_table,)
        else:
            tables = tuple(source_table)
        object.__setattr__(self, "source_table", tables)
        object.__setattr__(self, "date_column", str(date_column))
        object.__setattr__(self, "window", str(window))


@dataclass(frozen=True)
class Scd2Spec:
    key: tuple[str, ...]
    origin_column: str | None
    volatile_columns: tuple[str, ...]
    resolve: ResolveSpec | None
    reference: bool
    hash_columns: tuple[str, ...]


def load_scd2_spec(contract: dict[str, Any]) -> Scd2Spec | None:
    block = contract.get("scd2")
    if not block:
        return None
    resolve = None
    if block.get("resolve"):
        r = block["resolve"]
        if r["window"] not in WINDOWS:
            raise ValueError(f"{contract['dataset']}: scd2.resolve.window must be one of {WINDOWS}, got {r['window']!r}")
        resolve = ResolveSpec(r["source_table"], str(r["date_column"]), str(r["window"]))
    key = tuple(block["key"])
    volatile = tuple(block.get("volatile_columns") or ())
    hash_columns = tuple(
        column["name"] for column in contract["columns"]
        if column["name"] not in key and column["name"] not in volatile
    )
    return Scd2Spec(
        key=key,
        origin_column=block.get("origin_column"),
        volatile_columns=volatile,
        resolve=resolve,
        reference=bool(block.get("reference", False)),
        hash_columns=hash_columns,
    )
