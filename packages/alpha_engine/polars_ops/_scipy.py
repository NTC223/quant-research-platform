from __future__ import annotations

import numpy as np
import polars as pl

from alpha_engine.errors import UnsupportedOperatorError


def _ppf(values: pl.Series, driver: str, sigma: float = 1.0) -> pl.Series:
    from scipy import stats

    dist = {"gaussian": stats.norm, "cauchy": stats.cauchy, "uniform": stats.uniform}.get(driver)
    if dist is None:
        raise UnsupportedOperatorError(f"Unsupported quantile driver '{driver}'")
    arr = values.to_numpy(allow_copy=True).astype("float64")
    out = np.full_like(arr, np.nan)
    finite = ~np.isnan(arr)
    out[finite] = dist.ppf(arr[finite], scale=sigma)
    return pl.Series(out, nan_to_null=True)


def _cdf(values: pl.Series) -> pl.Series:
    from scipy import stats

    arr = values.to_numpy(allow_copy=True).astype("float64")
    out = np.full_like(arr, np.nan)
    finite = ~np.isnan(arr)
    out[finite] = stats.norm.cdf(arr[finite])
    return pl.Series(out, nan_to_null=True)
