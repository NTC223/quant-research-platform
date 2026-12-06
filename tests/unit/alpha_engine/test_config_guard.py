from __future__ import annotations

import polars as pl
import pytest

from alpha_engine.errors import EvaluationError
from alpha_engine.polars_ops.config_guard import config_int, config_number
from alpha_engine.polars_ops.cross_sectional import CROSS_SECTIONAL_OPERATORS


def test_config_number_rejects_string():
    with pytest.raises(EvaluationError):
        config_number("pnl_returns", "scale", "scale")


def test_config_number_rejects_bool_and_none_and_expr():
    with pytest.raises(EvaluationError):
        config_number(True, "scale", "scale")
    with pytest.raises(EvaluationError):
        config_number(None, "scale", "scale")
    with pytest.raises(EvaluationError):
        config_number(pl.col("x"), "scale", "scale")


def test_config_number_accepts_int_float():
    assert config_number(2, "scale", "scale") == 2.0
    assert config_number(2.5, "scale", "scale") == 2.5
    assert isinstance(config_number(2, "scale", "scale"), float)


def test_config_int_rejects_string():
    with pytest.raises(EvaluationError):
        config_int("pnl_returns", "ts_regression", "rettype")


def test_config_int_rejects_bool_and_none_and_expr():
    with pytest.raises(EvaluationError):
        config_int(True, "ts_regression", "rettype")
    with pytest.raises(EvaluationError):
        config_int(None, "ts_regression", "rettype")
    with pytest.raises(EvaluationError):
        config_int(pl.col("x"), "ts_regression", "rettype")


def test_config_int_rejects_fractional_float():
    with pytest.raises(EvaluationError):
        config_int(2.5, "ts_regression", "rettype")


def test_config_int_accepts_int_and_integer_float():
    assert config_int(2, "ts_regression", "rettype") == 2
    assert config_int(2.0, "ts_regression", "rettype") == 2
    assert isinstance(config_int(2.0, "ts_regression", "rettype"), int)


def test_scale_op_rejects_string_param():
    with pytest.raises(EvaluationError):
        CROSS_SECTIONAL_OPERATORS["scale"](pl.col("close"), scale="pnl_returns")
