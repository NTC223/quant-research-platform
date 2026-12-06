from __future__ import annotations

import datetime as dt

import polars as pl

from alpha_dsl import InMemoryFieldCatalog, analyze, build_dag, parse
from alpha_dsl.types import ValueType
from alpha_engine.polars_evaluator import evaluate_dag

D0 = dt.date(2024, 6, 1)


def _as_float(values):
    return [None if v is None else float(v) for v in values]


def ts_frame(**cols) -> pl.DataFrame:
    n = len(next(iter(cols.values())))
    data = {"date": [D0 + dt.timedelta(days=i) for i in range(n)], "security_id": ["A"] * n}
    for name, values in cols.items():
        data[name] = values if isinstance(values[0], str) else _as_float(values)
    return pl.DataFrame(data)


def cs_frame(**cols) -> pl.DataFrame:
    n = len(next(iter(cols.values())))
    data = {"date": [D0] * n, "security_id": [f"S{i}" for i in range(n)]}
    for name, values in cols.items():
        data[name] = values if any(isinstance(v, str) for v in values) else _as_float(values)
    return pl.DataFrame(data)


def _default_fields(frame: pl.DataFrame) -> dict[str, ValueType]:
    fields = {}
    for name, dtype in frame.schema.items():
        if name in ("date", "security_id"):
            continue
        fields[name] = ValueType.GROUP_FIELD if dtype == pl.String else ValueType.NUMERIC_MATRIX
    return fields


def run_expr(expr: str, frame: pl.DataFrame, fields: dict[str, ValueType] | None = None) -> list:
    catalog = InMemoryFieldCatalog(fields or _default_fields(frame))
    dag = build_dag(analyze(parse(expr), catalog)).to_dict()
    out = evaluate_dag(dag, frame.sort(["security_id", "date"]))
    values = out[dag["outputs"]["alpha.final"]].to_list()
    return [round(v, 6) if isinstance(v, float) else v for v in values]
