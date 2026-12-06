from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from operator_accuracy.sources.base import Source


def all_sources() -> list[Source]:
    sources: list[Source] = []
    try:
        from operator_accuracy.sources.definition import DefinitionSource
        sources.append(DefinitionSource())
    except ImportError:
        pass

    try:
        from operator_accuracy.sources.numpy_src import NumpySource
        sources.append(NumpySource())
    except ImportError:
        pass

    try:
        from operator_accuracy.sources.scipy_src import ScipySource
        sources.append(ScipySource())
    except ImportError:
        pass

    try:
        from operator_accuracy.sources.pandas_src import PandasSource
        sources.append(PandasSource())
    except ImportError:
        pass

    try:
        from operator_accuracy.sources.bottleneck_src import BottleneckSource
        sources.append(BottleneckSource())
    except ImportError:
        pass

    try:
        from operator_accuracy.sources.talib_src import TalibSource
        sources.append(TalibSource())
    except ImportError:
        pass

    try:
        from operator_accuracy.sources.statsmodels_src import StatsmodelsSource
        sources.append(StatsmodelsSource())
    except ImportError:
        pass

    try:
        from operator_accuracy.sources.qlib_src import QlibSource
        sources.append(QlibSource())
    except ImportError:
        pass

    try:
        from operator_accuracy.sources.brain_src import BrainSource
        sources.append(BrainSource())
    except ImportError:
        pass

    return sources

