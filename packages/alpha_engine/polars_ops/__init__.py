from __future__ import annotations

from typing import Callable
import polars as pl

from .cross_sectional import CROSS_SECTIONAL_OPERATORS, UNIVERSE_MASK_COLUMN
from .elementwise import ELEMENTWISE_OPERATORS
from .group import GROUP_OPERATORS
from .group_windowed import GROUP_WINDOWED_OPERATORS
from .sequential import SEQUENTIAL_OPERATORS
from .timeseries import TIMESERIES_OPERATORS
from .windowed import WINDOWED_OPERATORS

POLARS_OPERATORS: dict[str, Callable[..., pl.Expr]] = {
    **ELEMENTWISE_OPERATORS,
    **CROSS_SECTIONAL_OPERATORS,
    **GROUP_OPERATORS,
    **TIMESERIES_OPERATORS,
    **WINDOWED_OPERATORS,
    **GROUP_WINDOWED_OPERATORS,
    **SEQUENTIAL_OPERATORS,
}

_duplicates = sum(
    len(d) for d in (
        ELEMENTWISE_OPERATORS, CROSS_SECTIONAL_OPERATORS, GROUP_OPERATORS,
        TIMESERIES_OPERATORS, WINDOWED_OPERATORS, GROUP_WINDOWED_OPERATORS,
        SEQUENTIAL_OPERATORS,
    )
) - len(POLARS_OPERATORS)
assert _duplicates == 0, (
    f"{_duplicates} tên operator bị khai báo ở hai tầng -- ** ** đã nuốt mất một bản. "
    "Mỗi operator thuộc đúng một tầng."
)

__all__ = ["POLARS_OPERATORS", "UNIVERSE_MASK_COLUMN"]
