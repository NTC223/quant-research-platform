from __future__ import annotations

import math
from typing import Any

import numpy as np
import scipy.stats

from operator_accuracy.cases import OperatorCase
from operator_accuracy.core import Convention, Level, NotApplicable, SourceOutput
from operator_accuracy.panel import Panel
from operator_accuracy.sources.base import Source
from operator_accuracy.windows import sliding

SCIPY_NATIVE_OPS: frozenset[str] = frozenset({
    "rank", "group_rank", "densify", "zscore",
})

SCIPY_KERNEL_OPS: frozenset[str] = frozenset({
    "ts_rank", "ts_corr", "ts_regression",
})

SCIPY_COMPOSED_OPS: frozenset[str] = frozenset({
    "quantile",
})


class ScipySource(Source):
    id: str = "scipy"

    def available(self) -> bool:
        return True

    def version(self) -> str:
        return scipy.__version__

    def core(self, operator: str) -> str:
        return "scipy"

    def level(self, operator: str) -> Level:
        if operator in SCIPY_NATIVE_OPS:
            return Level.NATIVE
        if operator in SCIPY_KERNEL_OPS:
            return Level.KERNEL
        if operator in SCIPY_COMPOSED_OPS:
            return Level.COMPOSED
        return Level.EXTERNAL

    def supports(self, case: OperatorCase) -> bool:
        op = case.operator
        if op in SCIPY_NATIVE_OPS or op in SCIPY_COMPOSED_OPS:
            return True
        if op in SCIPY_KERNEL_OPS:
            if op == "ts_regression":
                lag = int(case.params.get("lag", 0))
                rettype = int(case.params.get("rettype", 0))
                return lag == 0 and rettype in (0, 1, 2, 3, 6)
            return True
        return False

    def compute(self, case: OperatorCase, panel: Panel) -> SourceOutput:
        op = case.operator
        if not self.supports(case):
            raise NotApplicable(f"ScipySource không hỗ trợ ca kiểm thử: {case.case_id}")

        if op in SCIPY_NATIVE_OPS:
            val, raw, convs = self._compute_native(case, panel)
            lvl = Level.NATIVE
        elif op in SCIPY_KERNEL_OPS:
            val, raw, convs = self._compute_kernel(case, panel)
            lvl = Level.KERNEL
        elif op in SCIPY_COMPOSED_OPS:
            val, raw, convs = self._compute_composed(case, panel)
            lvl = Level.COMPOSED
        else:
            raise NotApplicable(f"Không tìm thấy router cho {op}")

        return SourceOutput(
            value=val,
            raw=raw,
            conventions=convs,
            level=lvl,
            core=self.core(op),
        )

    def _compute_native(
        self, case: OperatorCase, panel: Panel
    ) -> tuple[np.ndarray, np.ndarray | None, tuple[Convention, ...]]:
        op = case.operator
        n_rows = panel.n_rows
        out = np.full(n_rows, np.nan, dtype=np.float64)
        raw_out: np.ndarray | None = None
        convs: list[Convention] = []

        if op == "rank":
            x = panel.col("x")
            raw_out = np.full(n_rows, np.nan, dtype=np.float64)
            convs.append(Convention(
                name="rankdata_to_unit_interval",
                kind="output_shim",
                formula="(r - 1) / (n - 1) với n <= 1 -> 0.0",
                reason="scipy.stats.rankdata trả hạng 1..n; WQ rank chuẩn hoá về [0, 1] theo (r-1)/(n-1) theo operators.md §4"
            ))
            for date_indices in panel.by_date():
                vx = x[date_indices]
                valid_mask = ~np.isnan(vx)
                n = np.sum(valid_mask)
                if n == 0:
                    continue
                elif n == 1:
                    raw_out[date_indices[valid_mask]] = 1.0
                    out[date_indices[valid_mask]] = 0.0
                else:
                    r = scipy.stats.rankdata(vx[valid_mask], method="average")
                    raw_out[date_indices[valid_mask]] = r
                    out[date_indices[valid_mask]] = (r - 1.0) / (n - 1.0)
            return out, raw_out, tuple(convs)

        if op == "group_rank":
            x = panel.col("x")
            g = panel.col("g")
            raw_out = np.full(n_rows, np.nan, dtype=np.float64)
            convs.append(Convention(
                name="rankdata_to_unit_interval",
                kind="output_shim",
                formula="(r - 1) / (n - 1) với n <= 1 -> 0.5 (đo BRAIN 2026-09-28, V-24a/b/d)",
                reason="scipy.stats.rankdata trả hạng 1..n; WQ group_rank chuẩn hoá về [0, 1] theo (r-1)/(n-1) theo operators.md §7"
            ))
            for date_indices in panel.by_date():
                vx = x[date_indices]
                vg = g[date_indices]
                for grp in np.unique(vg):
                    if grp is None or (isinstance(grp, float) and np.isnan(grp)):
                        continue
                    grp_mask = vg == grp
                    sub_idx = date_indices[grp_mask]
                    sub_x = vx[grp_mask]
                    valid_mask = ~np.isnan(sub_x)
                    n = np.sum(valid_mask)
                    if n == 0:
                        continue
                    elif n == 1:
                        raw_out[sub_idx[valid_mask]] = 1.0
                        out[sub_idx[valid_mask]] = 0.5
                    else:
                        r = scipy.stats.rankdata(sub_x[valid_mask], method="average")
                        raw_out[sub_idx[valid_mask]] = r
                        out[sub_idx[valid_mask]] = (r - 1.0) / (n - 1.0)
            return out, raw_out, tuple(convs)

        if op == "densify":
            g = panel.col("g")
            raw_out = np.full(n_rows, np.nan, dtype=np.float64)
            convs.append(Convention(
                name="rankdata_dense_zero_based",
                kind="output_shim",
                formula="r - 1",
                reason="scipy.stats.rankdata method='dense' trả hạng 1..k; WQ densify đánh số 0..k-1 theo operators.md §1"
            ))
            for date_indices in panel.by_date():
                vg = g[date_indices]
                valid_mask = np.array([
                    val is not None and not (isinstance(val, float) and math.isnan(val))
                    for val in vg
                ])
                if not valid_mask.any():
                    continue
                str_arr = np.array([str(val) for val in vg[valid_mask]], dtype=object)
                r = scipy.stats.rankdata(str_arr, method="dense").astype(np.float64)
                raw_out[date_indices[valid_mask]] = r
                out[date_indices[valid_mask]] = r - 1.0
            return out, raw_out, tuple(convs)

        if op == "zscore":
            x = panel.col("x")
            for date_indices in panel.by_date():
                vx = x[date_indices]
                valid_mask = ~np.isnan(vx)
                n = np.sum(valid_mask)
                if n <= 1:
                    continue
                with np.errstate(invalid="ignore"):
                    zs = scipy.stats.zscore(vx, ddof=0, nan_policy="omit")
                out[date_indices] = zs
            return out, None, ()

        raise NotApplicable(f"Chưa có cài đặt native cho {op}")

    def _compute_kernel(
        self, case: OperatorCase, panel: Panel
    ) -> tuple[np.ndarray, np.ndarray | None, tuple[Convention, ...]]:
        op = case.operator
        d = int(case.params["d"])
        n_rows = panel.n_rows
        out = np.full(n_rows, np.nan, dtype=np.float64)
        raw_out: np.ndarray | None = None
        convs: list[Convention] = []

        if op == "ts_rank":
            constant = float(case.params.get("constant", 0.0))
            raw_out = np.full(n_rows, np.nan, dtype=np.float64)
            convs.append(Convention(
                name="ts_rankdata_to_unit_interval",
                kind="output_shim",
                formula="(r[-1] - 1) / (d - 1) + constant",
                reason="scipy.stats.rankdata trả 1..d; WQ ts_rank chuẩn hoá phần tử cuối về [0, 1] + constant theo operators.md §3"
            ))
            for idx in panel.by_symbol():
                x_sym = panel.col("x")[idx]
                m = len(idx)
                for pos in range(d - 1, m):
                    window = x_sym[pos - d + 1 : pos + 1]
                    if np.isnan(window).any():
                        continue
                    if d == 1:
                        raw_out[idx[pos]] = 1.0
                        out[idx[pos]] = 0.0 + constant
                    else:
                        r = scipy.stats.rankdata(window, method="average")[-1]
                        raw_out[idx[pos]] = r
                        out[idx[pos]] = ((r - 1.0) / (d - 1.0)) + constant
            return out, raw_out, tuple(convs)

        if op == "ts_corr":
            x_all = panel.col("x")
            y_all = panel.col("y")
            for idx in panel.by_symbol():
                m = len(idx)
                for pos in range(d - 1, m):
                    wx = x_all[idx[pos - d + 1 : pos + 1]]
                    wy = y_all[idx[pos - d + 1 : pos + 1]]
                    if np.isnan(wx).any() or np.isnan(wy).any():
                        continue
                    with np.errstate(invalid="ignore"):
                        try:
                            res = scipy.stats.pearsonr(wx, wy)
                            out[idx[pos]] = res.statistic
                        except (ValueError, FloatingPointError):
                            pass
            return out, None, ()

        if op == "ts_regression":
            rettype = int(case.params.get("rettype", 0))
            lag = int(case.params.get("lag", 0))
            if lag != 0 or rettype not in (0, 1, 2, 3, 6):
                raise NotApplicable(f"SciPy linregress chỉ hỗ trợ rettype in (0,1,2,3,6) và lag=0; nhận rettype={rettype}, lag={lag}")

            expr = case.expression
            prefix = "ts_regression("
            call_str = expr[expr.find(prefix) + len(prefix) : expr.rfind(")")]
            args = [a.strip() for a in call_str.split(",")]
            arg_y, arg_x = args[0], args[1]
            col_y = panel.col(arg_y) if arg_y in panel.frame.columns else panel.col("y")
            col_x = panel.col(arg_x) if arg_x in panel.frame.columns else panel.col("x")

            convs.append(Convention(
                name="drop_nan_pairs",
                kind="input_prep",
                formula="pairs[~isnan(x) & ~isnan(y)]",
                reason="scipy.stats.linregress không có nan_policy, loại bỏ các cặp có NaN trong cửa sổ theo WQ §3"
            ))

            for idx in panel.by_symbol():
                m = len(idx)
                for pos in range(m):
                    start = max(0, pos - d + 1)
                    wy = col_y[idx[start : pos + 1]]
                    wx = col_x[idx[start : pos + 1]]
                    mask = ~np.isnan(wx) & ~np.isnan(wy)
                    valid_x = wx[mask]
                    valid_y = wy[mask]
                    if len(valid_x) < 2 or np.all(valid_x == valid_x[0]):
                        continue

                    res = scipy.stats.linregress(valid_x, valid_y)
                    today_x = col_x[idx[pos]]
                    today_y = col_y[idx[pos]]

                    if rettype == 0:
                        if np.isnan(today_x) or np.isnan(today_y):
                            continue
                        fitted = res.intercept + res.slope * today_x
                        out[idx[pos]] = today_y - fitted
                    elif rettype == 1:
                        out[idx[pos]] = res.intercept
                    elif rettype == 2:
                        out[idx[pos]] = res.slope
                    elif rettype == 3:
                        if np.isnan(today_x):
                            continue
                        out[idx[pos]] = res.intercept + res.slope * today_x
                    elif rettype == 6:
                        out[idx[pos]] = res.rvalue ** 2

            return out, None, tuple(convs)

        raise NotApplicable(f"Chưa có cài đặt kernel cho {op}")

    def _compute_composed(
        self, case: OperatorCase, panel: Panel
    ) -> tuple[np.ndarray, np.ndarray | None, tuple[Convention, ...]]:
        op = case.operator
        if op == "quantile":
            driver = str(case.params.get("driver", "gaussian"))
            sigma = float(case.params.get("sigma", 1.0))
            x = panel.col("x")
            n_rows = panel.n_rows
            out = np.full(n_rows, np.nan, dtype=np.float64)
            raw_out = np.full(n_rows, np.nan, dtype=np.float64)
            convs = (Convention(
                name="quantile_shift_and_ppf",
                kind="output_shim",
                formula="ppf(1/n + rank*(1 - 2/n))",
                reason="WQ quantile ánh xạ hạng vào [1/n, 1 - 1/n] rồi lấy phân vị nghịch đảo phân phối tương ứng theo operators.md §4"
            ),)

            for date_indices in panel.by_date():
                vx = x[date_indices]
                valid_mask = ~np.isnan(vx)
                n = np.sum(valid_mask)
                if n <= 1:
                    continue

                r = scipy.stats.rankdata(vx[valid_mask], method="average")
                norm_rank = (r - 1.0) / (n - 1.0)
                raw_out[date_indices[valid_mask]] = norm_rank

                shifted = (1.0 / n) + norm_rank * (1.0 - 2.0 / n)
                if driver == "gaussian":
                    val = scipy.stats.norm.ppf(shifted) * sigma
                elif driver == "cauchy":
                    val = scipy.stats.cauchy.ppf(shifted) * sigma
                elif driver == "uniform":
                    val = (shifted - 0.5) * sigma
                else:
                    raise NotApplicable(f"Phân phối driver không hỗ trợ: {driver}")

                out[date_indices[valid_mask]] = val

            return out, raw_out, convs

        raise NotApplicable(f"Chưa có cài đặt composed cho {op}")
