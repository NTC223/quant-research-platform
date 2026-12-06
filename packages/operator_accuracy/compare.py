from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from operator_accuracy.core import Convention, Label, SourceOutput
from operator_accuracy.tolerances import Tolerance


@dataclass
class CompareResult:
    n_rows: int
    n_compared: int
    mask_agreement: float
    mask_mismatches: list[int]
    max_abs_err: float
    max_rel_err: float
    rmse: float
    p99_abs_err: float
    within_tolerance: bool
    scale: float
    norm_max_err: float
    nrmse: float


def compare(
    engine: np.ndarray,
    ref: np.ndarray,
    tol: Tolerance,
    scale: float | None = None,
) -> CompareResult:
    e = np.asarray(engine, dtype=np.float64).flatten()
    r = np.asarray(ref, dtype=np.float64).flatten()
    
    e = np.where(np.isinf(e), np.nan, e)
    r = np.where(np.isinf(r), np.nan, r)
    
    n_rows = len(e)
    mask_e = np.isnan(e)
    mask_r = np.isnan(r)
    agree = (mask_e == mask_r)
    mask_agreement = float(np.mean(agree)) if n_rows > 0 else 1.0
    mask_mismatches = np.where(~agree)[0][:20].tolist()
    
    overlap = (~mask_e) & (~mask_r)
    n_compared = int(np.sum(overlap))
    
    if n_compared == 0:
        return CompareResult(
            n_rows=n_rows,
            n_compared=0,
            mask_agreement=mask_agreement,
            mask_mismatches=mask_mismatches,
            max_abs_err=float("nan"),
            max_rel_err=float("nan"),
            rmse=float("nan"),
            p99_abs_err=float("nan"),
            within_tolerance=(mask_agreement == 1.0),
            scale=float("nan"),
            norm_max_err=float("nan"),
            nrmse=float("nan"),
        )
    
    diff = np.abs(e[overlap] - r[overlap])
    b_abs = np.abs(r[overlap])
    a_abs = np.abs(e[overlap])
    
    max_abs_err = float(np.max(diff))
    rmse = float(np.sqrt(np.mean(diff ** 2)))
    p99_abs_err = float(np.percentile(diff, 99))
    
    s_b = float(np.max(b_abs))
    if s_b > 0.0:
        S = s_b
    else:
        s_a = float(np.max(a_abs))
        S = s_a if s_a > 0.0 else 0.0

    scale_val = S

    if S == 0.0:
        norm_max_err = 0.0
        nrmse = 0.0
        max_rel_err = 0.0 if max_abs_err == 0.0 else float("nan")
    else:
        norm_max_err = max_abs_err / S
        nrmse = rmse / S
        rel_mask = b_abs >= 1e-6 * S
        if np.any(rel_mask):
            max_rel_err = float(np.max(diff[rel_mask] / b_abs[rel_mask]))
        else:
            max_rel_err = 0.0 if max_abs_err == 0.0 else float("nan")

    if tol.exact:
        cell_within = bool(np.all(diff == 0.0))
    else:
        cell_within = bool(norm_max_err <= tol.ne)
    within_tolerance = bool((mask_agreement == 1.0) and cell_within)
    
    return CompareResult(
        n_rows=n_rows,
        n_compared=n_compared,
        mask_agreement=mask_agreement,
        mask_mismatches=mask_mismatches,
        max_abs_err=max_abs_err,
        max_rel_err=max_rel_err,
        rmse=rmse,
        p99_abs_err=p99_abs_err,
        within_tolerance=within_tolerance,
        scale=scale_val,
        norm_max_err=norm_max_err,
        nrmse=nrmse,
    )


def compare_partition(
    engine: np.ndarray,
    ref: np.ndarray,
    date_groups: list[np.ndarray],
) -> CompareResult:
    e = np.asarray(engine, dtype=np.float64).flatten()
    r = np.asarray(ref, dtype=np.float64).flatten()
    
    e = np.where(np.isinf(e), np.nan, e)
    r = np.where(np.isinf(r), np.nan, r)
    
    n_rows = len(e)
    mask_e = np.isnan(e)
    mask_r = np.isnan(r)
    agree = (mask_e == mask_r)
    mask_agreement = float(np.mean(agree)) if n_rows > 0 else 1.0
    mask_mismatches = np.where(~agree)[0][:20].tolist()
    
    overlap = (~mask_e) & (~mask_r)
    n_compared = int(np.sum(overlap))
    
    total_violations = 0
    for group_indices in date_groups:
        idx_g = [int(i) for i in group_indices if overlap[i]]
        if not idx_g:
            continue
            
        e_to_r: dict[float, float] = {}
        r_to_e: dict[float, float] = {}
        
        for i in idx_g:
            val_e = float(e[i])
            val_r = float(r[i])
            violation = False
            
            if val_e in e_to_r:
                if e_to_r[val_e] != val_r:
                    violation = True
            else:
                e_to_r[val_e] = val_r
                
            if val_r in r_to_e:
                if r_to_e[val_r] != val_e:
                    violation = True
            else:
                r_to_e[val_r] = val_e
                
            if violation:
                total_violations += 1
                
    if n_compared == 0:
        return CompareResult(
            n_rows=n_rows,
            n_compared=0,
            mask_agreement=mask_agreement,
            mask_mismatches=mask_mismatches,
            max_abs_err=float("nan"),
            max_rel_err=float("nan"),
            rmse=float("nan"),
            p99_abs_err=float("nan"),
            within_tolerance=(mask_agreement == 1.0),
            scale=float("nan"),
            norm_max_err=float("nan"),
            nrmse=float("nan"),
        )
        
    within_tolerance = bool((mask_agreement == 1.0) and (total_violations == 0))
    s_part = float(np.max(np.abs(r[overlap])))
    if total_violations == 0:
        norm_err = 0.0
        nrmse_val = 0.0
    else:
        s_denom = s_part if s_part > 0 else 1.0
        norm_err = float(total_violations) / s_denom
        nrmse_val = float(np.sqrt(total_violations / max(n_compared, 1))) / s_denom

    return CompareResult(
        n_rows=n_rows,
        n_compared=n_compared,
        mask_agreement=mask_agreement,
        mask_mismatches=mask_mismatches,
        max_abs_err=float(total_violations),
        max_rel_err=float(total_violations) / max(n_compared, 1),
        rmse=float(np.sqrt(total_violations / max(n_compared, 1))),
        p99_abs_err=float(total_violations),
        within_tolerance=within_tolerance,
        scale=s_part,
        norm_max_err=norm_err,
        nrmse=nrmse_val,
    )


def classify(result: CompareResult, output: SourceOutput, known: bool) -> Label:
    if not result.within_tolerance:
        return Label.KNOWN_DIVERGENCE if known else Label.MISMATCH
    if len(output.conventions) > 0:
        return Label.MATCH_WITH_SHIM
    return Label.MATCH
