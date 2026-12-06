from __future__ import annotations

from typing import Callable

import numpy as np

from operator_accuracy.cases import OperatorCase
from operator_accuracy.core import Level, NotApplicable, SourceOutput
from operator_accuracy.panel import Panel
from operator_accuracy.sources.base import Source
from operator_accuracy.sources.definition import cross_sectional, elementwise, group, special, timeseries

DISPATCH_TABLE: dict[str, Callable[[Panel, OperatorCase], np.ndarray]] = {
    "abs": elementwise.compute_abs,
    "add": elementwise.compute_add,
    "subtract": elementwise.compute_subtract,
    "multiply": elementwise.compute_multiply,
    "divide": elementwise.compute_divide,
    "inverse": elementwise.compute_inverse,
    "log": elementwise.compute_log,
    "max": elementwise.compute_max,
    "min": elementwise.compute_min,
    "power": elementwise.compute_power,
    "reverse": elementwise.compute_reverse,
    "sign": elementwise.compute_sign,
    "signed_power": elementwise.compute_signed_power,
    "sqrt": elementwise.compute_sqrt,
    "and": elementwise.compute_and,
    "or": elementwise.compute_or,
    "not": elementwise.compute_not,
    "if_else": elementwise.compute_if_else,
    "less": elementwise.compute_less,
    "less_equal": elementwise.compute_less_equal,
    "greater": elementwise.compute_greater,
    "greater_equal": elementwise.compute_greater_equal,
    "equal": elementwise.compute_equal,
    "not_equal": elementwise.compute_not_equal,
    "is_nan": elementwise.compute_is_nan,
    "pasteurize": elementwise.compute_pasteurize,
    "densify": cross_sectional.compute_densify,
    "rank": cross_sectional.compute_rank,
    "zscore": cross_sectional.compute_zscore,
    "scale": cross_sectional.compute_scale,
    "normalize": cross_sectional.compute_normalize,
    "winsorize": cross_sectional.compute_winsorize,
    "quantile": cross_sectional.compute_quantile,
    "bucket": cross_sectional.compute_bucket,
    "group_mean": group.compute_group_mean,
    "group_neutralize": group.compute_group_neutralize,
    "group_rank": group.compute_group_rank,
    "group_scale": group.compute_group_scale,
    "group_zscore": group.compute_group_zscore,
    "ts_mean": timeseries.compute_ts_mean,
    "ts_sum": timeseries.compute_ts_sum,
    "ts_std_dev": timeseries.compute_ts_std_dev,
    "ts_zscore": timeseries.compute_ts_zscore,
    "ts_delay": timeseries.compute_ts_delay,
    "ts_delta": timeseries.compute_ts_delta,
    "ts_product": timeseries.compute_ts_product,
    "ts_rank": timeseries.compute_ts_rank,
    "ts_arg_max": timeseries.compute_ts_arg_max,
    "ts_arg_min": timeseries.compute_ts_arg_min,
    "ts_count_nans": timeseries.compute_ts_count_nans,
    "ts_av_diff": timeseries.compute_ts_av_diff,
    "ts_scale": timeseries.compute_ts_scale,
    "last_diff_value": timeseries.compute_last_diff_value,
    "ts_decay_linear": timeseries.compute_ts_decay_linear,
    "ts_corr": timeseries.compute_ts_corr,
    "ts_covariance": timeseries.compute_ts_covariance,
    "ts_regression": timeseries.compute_ts_regression,
    "ts_quantile": timeseries.compute_ts_quantile,
    "ts_backfill": timeseries.compute_ts_backfill,
    "kth_element": timeseries.compute_kth_element,
    "days_from_last_change": timeseries.compute_days_from_last_change,
    "ts_step": timeseries.compute_ts_step,
    "hump": special.compute_hump,
    "trade_when": special.compute_trade_when,
    "group_backfill": special.compute_group_backfill,
}


class DefinitionSource(Source):
    id: str = "definition"

    def available(self) -> bool:
        return True

    def version(self) -> str:
        return "pure-python-v1"

    def supports(self, case: OperatorCase) -> bool:
        return case.operator in DISPATCH_TABLE

    def level(self, operator: str) -> Level:
        return Level.DEFINITION

    def core(self, operator: str) -> str:
        return "definition-python"

    def compute(self, case: OperatorCase, panel: Panel) -> SourceOutput:
        handler = DISPATCH_TABLE.get(case.operator)
        if handler is None:
            raise NotApplicable(f"Operator {case.operator} chưa được hỗ trợ trong DefinitionSource Task 6")

        val = handler(panel, case)
        return SourceOutput(
            value=val,
            raw=None,
            conventions=(),
            level=Level.DEFINITION,
            core="definition-python",
        )
