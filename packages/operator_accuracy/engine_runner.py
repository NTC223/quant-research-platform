from __future__ import annotations

import numpy as np
import polars as pl

from alpha_dsl import InMemoryFieldCatalog, analyze, build_dag, parse
from alpha_dsl.types import ValueType
from alpha_engine.entity import ENTITY_KEY
from alpha_engine.polars_evaluator import evaluate_dag
from operator_accuracy.cases import OperatorCase
from operator_accuracy.panel import Panel

_CATALOG_FIELDS: dict[str, ValueType] = {
    "x": ValueType.NUMERIC_MATRIX,
    "y": ValueType.NUMERIC_MATRIX,
    "x_t": ValueType.NUMERIC_MATRIX,
    "g": ValueType.GROUP_FIELD,
}


def run_case(case: OperatorCase, panel: Panel) -> np.ndarray:
    catalog = InMemoryFieldCatalog(_CATALOG_FIELDS)
    ast = parse(case.expression)
    analyzed = analyze(ast, catalog)
    dag = build_dag(analyzed).to_dict()
    
    out_frame = evaluate_dag(dag, panel.frame)
    output_col = dag["outputs"]["alpha.final"]
    
    if ENTITY_KEY in out_frame.columns and "date" in out_frame.columns:
        if not (
            (out_frame[ENTITY_KEY] == panel.frame[ENTITY_KEY]).all()
            and (out_frame["date"] == panel.frame["date"]).all()
        ):
            aligned = panel.frame.select([ENTITY_KEY, "date"]).join(
                out_frame.select([ENTITY_KEY, "date", output_col]),
                on=[ENTITY_KEY, "date"],
                how="left",
            )
            out_series = aligned[output_col]
        else:
            out_series = out_frame[output_col]
    else:
        out_series = out_frame[output_col]

    if out_series.dtype == pl.Boolean:
        return np.where(out_series.fill_null(False).to_numpy(), 1.0, 0.0)
    if out_series.dtype != pl.Float64:
        out_series = out_series.cast(pl.Float64)
        
    return out_series.to_numpy()
