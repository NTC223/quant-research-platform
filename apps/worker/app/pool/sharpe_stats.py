from __future__ import annotations

from dataclasses import dataclass
import math
import numpy as np
from scipy.stats import kurtosis, norm, skew

EULER_MASCHERONI: float = 0.5772156649


@dataclass(frozen=True)
class Moments:
    sr: float
    skew: float
    kurt: float
    n: int


def daily_moments(r: np.ndarray) -> Moments | None:
    arr = np.asarray(r, dtype=float)
    n = len(arr)
    if n < 2:
        return None
    std = float(np.std(arr, ddof=1))
    if std == 0.0 or math.isnan(std):
        return None
    sr = float(np.mean(arr) / std)
    sk = float(skew(arr))
    kt = float(kurtosis(arr, fisher=False))
    return Moments(sr=sr, skew=sk, kurt=kt, n=n)


def psr(sr: float, sr_star: float, n: int, skew: float, kurt: float) -> float:
    if n <= 1:
        return 0.0
    denom_sq = 1.0 - skew * sr + ((kurt - 1.0) / 4.0) * (sr**2)
    if denom_sq <= 0.0:
        if sr > sr_star:
            return 1.0
        if sr == sr_star:
            return 0.5
        return 0.0
    stat = (sr - sr_star) * math.sqrt(n - 1) / math.sqrt(denom_sq)
    return float(norm.cdf(stat))


def expected_max_sharpe(trial_sr_var: float, n_trials: float) -> float:
    if n_trials <= 1.0 or trial_sr_var <= 0.0:
        return 0.0

    p1 = 1.0 - 1.0 / n_trials
    p2 = 1.0 - 1.0 / (n_trials * math.e)
    z1 = norm.ppf(p1)
    z2 = norm.ppf(p2)
    z = (1.0 - EULER_MASCHERONI) * z1 + EULER_MASCHERONI * z2
    val = math.sqrt(trial_sr_var) * z
    return max(0.0, float(val))
