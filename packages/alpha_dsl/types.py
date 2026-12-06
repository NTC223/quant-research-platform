from __future__ import annotations

from enum import Enum


class ValueType(str, Enum):
    SCALAR = "SCALAR"
    NUMERIC_MATRIX = "NUMERIC_MATRIX"
    GROUP_FIELD = "GROUP_FIELD"
    CONFIG = "CONFIG"


def is_numeric(value_type: ValueType) -> bool:
    return value_type in {ValueType.SCALAR, ValueType.NUMERIC_MATRIX}


def compatible_types(left: ValueType, right: ValueType) -> bool:
    if left == right:
        return True
    return {left, right} == {ValueType.SCALAR, ValueType.NUMERIC_MATRIX}


def common_numeric_type(left: ValueType, right: ValueType) -> ValueType:
    if left == ValueType.NUMERIC_MATRIX or right == ValueType.NUMERIC_MATRIX:
        return ValueType.NUMERIC_MATRIX
    return ValueType.SCALAR
