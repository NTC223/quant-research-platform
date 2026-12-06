from alpha_dsl import FieldSpec, ValueType
from alpha_dsl.fields import Grain


def test_fieldspec_defaults_symbol_daily():
    fs = FieldSpec("close", ValueType.NUMERIC_MATRIX)
    assert fs.grain == Grain.SYMBOL_DAILY
    assert fs.mart_column is None


def test_fieldspec_macro_grain():
    fs = FieldSpec("vix", ValueType.NUMERIC_MATRIX, grain=Grain.MACRO_DAILY, mart_column="vix")
    assert fs.grain == Grain.MACRO_DAILY
