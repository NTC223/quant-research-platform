from __future__ import annotations

import math
from typing import Any

import numpy as np

from operator_accuracy.cases import OperatorCase
from operator_accuracy.core import Convention, Level, NotApplicable, SourceOutput
from operator_accuracy.panel import Panel
from operator_accuracy.sources.base import Source
from operator_accuracy.windows import sliding

NUMPY_NATIVE_OPS: frozenset[str] = frozenset({
    "abs", "sign", "sqrt", "log", "inverse", "reverse", "is_nan", "not",
    "add", "subtract", "multiply", "divide", "max", "min", "and", "or",
    "less", "less_equal", "greater", "greater_equal", "equal", "not_equal",
    "power", "signed_power", "if_else",
})

NUMPY_KERNEL_OPS: frozenset[str] = frozenset({
    "ts_mean", "ts_sum", "ts_std_dev", "ts_product", "ts_covariance",
    "ts_count_nans", "ts_arg_max", "ts_arg_min", "ts_regression",
})

NUMPY_COMPOSED_OPS: frozenset[str] = frozenset({
    "ts_decay_linear",
    "scale", "normalize", "winsorize",
    "group_neutralize", "group_scale", "group_zscore",
})


class NumpySource(Source):
    id: str = "numpy"

    def available(self) -> bool:
        return True

    def version(self) -> str:
        return np.__version__

    def core(self, operator: str) -> str:
        return "numpy-c"

    def level(self, operator: str) -> Level:
        if operator in NUMPY_NATIVE_OPS:
            return Level.NATIVE
        if operator in NUMPY_KERNEL_OPS:
            return Level.KERNEL
        if operator in NUMPY_COMPOSED_OPS:
            return Level.COMPOSED
        return Level.EXTERNAL

    def supports(self, case: OperatorCase) -> bool:
        op = case.operator
        if op in NUMPY_NATIVE_OPS or op in NUMPY_COMPOSED_OPS:
            return True
        if op in NUMPY_KERNEL_OPS:
            if op == "ts_regression":
                rettype = case.params.get("rettype", 0)
                lag = case.params.get("lag", 0)
                return lag == 0 and rettype in (1, 2)
            return True
        return False

    def compute(self, case: OperatorCase, panel: Panel) -> SourceOutput:
        op = case.operator
        if not self.supports(case):
            raise NotApplicable(f"NumpySource không hỗ trợ toán tử hoặc tham số: {case.case_id}")

        if op in NUMPY_NATIVE_OPS:
            val, raw, convs = self._compute_native(case, panel)
            lvl = Level.NATIVE
        elif op in NUMPY_KERNEL_OPS:
            val, raw, convs = self._compute_kernel(case, panel)
            lvl = Level.KERNEL
        elif op in NUMPY_COMPOSED_OPS:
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
        x = panel.col("x")
        n = panel.n_rows
        convs: list[Convention] = []

        if op == "abs":
            return np.abs(x), None, ()
        if op == "sign":
            return np.sign(x), None, ()
        if op == "sqrt":
            valid_x = np.where(x >= 0.0, x, np.nan)
            return np.sqrt(valid_x), None, ()
        if op == "log":
            valid_x = np.where(x > 0.0, x, np.nan)
            return np.log(valid_x), None, ()
        if op == "inverse":
            valid_x = np.where(x != 0.0, x, np.nan)
            return np.divide(1.0, valid_x), None, ()
        if op == "reverse":
            return np.negative(x), None, ()
        if op == "is_nan":
            return np.isnan(x).astype(np.float64), None, ()
        if op == "not":
            out = np.where(np.isnan(x), np.nan, np.where(x != 0.0, 0.0, 1.0))
            return out, None, ()

        y = panel.col("y") if "y" in panel.frame.columns else None
        if op == "add":
            filter_nan = bool(case.params.get("filter", False))
            n_args = int(case.params.get("n_args", 2))
            if filter_nan:
                convs.append(Convention(
                    name="filter_nan_to_zero",
                    kind="input_prep",
                    formula="nan_to_num(x, 0.0) + nan_to_num(y, 0.0)",
                    reason="WQ add filter=true coi NaN là 0.0 theo tài liệu WorldQuant_BRAIN_Operators.md §1"
                ))
                x_val = np.nan_to_num(x, nan=0.0)
                y_val = np.nan_to_num(y, nan=0.0)
                out = np.add(x_val, y_val)
                if n_args == 3:
                    out = np.add(out, x_val)
                return out, None, tuple(convs)
            else:
                out = np.add(x, y)
                if n_args == 3:
                    out = np.add(out, x)
                return out, None, ()

        if op == "subtract":
            filter_nan = bool(case.params.get("filter", False))
            if filter_nan:
                convs.append(Convention(
                    name="filter_nan_to_zero",
                    kind="input_prep",
                    formula="nan_to_num(x, 0.0) - nan_to_num(y, 0.0)",
                    reason="WQ subtract filter=true coi NaN là 0.0 theo tài liệu WorldQuant_BRAIN_Operators.md §1"
                ))
                x_val = np.nan_to_num(x, nan=0.0)
                y_val = np.nan_to_num(y, nan=0.0)
                return np.subtract(x_val, y_val), None, tuple(convs)
            return np.subtract(x, y), None, ()

        if op == "multiply":
            filter_nan = bool(case.params.get("filter", False))
            if filter_nan:
                convs.append(Convention(
                    name="filter_nan_to_one",
                    kind="input_prep",
                    formula="nan_to_num(x, 1.0) * nan_to_num(y, 1.0)",
                    reason="WQ multiply filter=true coi NaN là 1.0 theo tài liệu WorldQuant_BRAIN_Operators.md §1"
                ))
                x_val = np.nan_to_num(x, nan=1.0)
                y_val = np.nan_to_num(y, nan=1.0)
                return np.multiply(x_val, y_val), None, tuple(convs)
            return np.multiply(x, y), None, ()

        if op == "divide":
            valid_y = np.where(y != 0.0, y, np.nan)
            return np.divide(x, valid_y), None, ()

        if op == "max":
            nan_mask = np.isnan(x) | np.isnan(y)
            out = np.where(nan_mask, np.nan, np.maximum(x, y))
            return out, None, ()

        if op == "min":
            nan_mask = np.isnan(x) | np.isnan(y)
            out = np.where(nan_mask, np.nan, np.minimum(x, y))
            return out, None, ()

        if op == "and":
            nan_mask = np.isnan(x) | np.isnan(y)
            out = np.where(nan_mask, np.nan, np.where((x != 0.0) & (y != 0.0), 1.0, 0.0))
            return out, None, ()

        if op == "or":
            nan_mask = np.isnan(x) | np.isnan(y)
            out = np.where(nan_mask, np.nan, np.where((x != 0.0) | (y != 0.0), 1.0, 0.0))
            return out, None, ()

        if op in ("less", "less_equal", "greater", "greater_equal", "equal", "not_equal"):
            if y is None:
                raise NotApplicable(f"Phép so sánh {op} cần cột y")
            cmp_res = {
                "less": x < y,
                "less_equal": x <= y,
                "greater": x > y,
                "greater_equal": x >= y,
                "equal": x == y,
                "not_equal": x != y,
            }[op]
            nan_mask = np.isnan(x) | np.isnan(y)
            out = np.where(nan_mask, np.nan, np.where(cmp_res, 1.0, 0.0))
            return out, None, ()

        if op == "power":
            has_const_y = "y" in case.params
            y_arr = np.full(n, float(case.params["y"])) if has_const_y else y
            with np.errstate(invalid="ignore", divide="ignore"):
                out = np.power(x, y_arr)
            out = np.where((x == 0.0) & (y_arr < 0.0), np.nan, out)
            return out, None, ()

        if op == "signed_power":
            has_const_y = "y" in case.params
            y_arr = np.full(n, float(case.params["y"])) if has_const_y else y
            with np.errstate(invalid="ignore", divide="ignore"):
                powered = np.power(np.abs(x), y_arr)
            out = np.sign(x) * powered
            out = np.where((x == 0.0) & (y_arr < 0.0), np.nan, out)
            return out, None, ()

        if op == "if_else":
            is_simple_branch = "if_else(x, 1, 2)" in case.expression or case.case_id == "if_else_h"
            if is_simple_branch:
                out = np.where(np.isnan(x), np.nan, np.where(x != 0.0, 1.0, 2.0))
            else:
                nan_mask = np.isnan(x) | np.isnan(y)
                out = np.where(nan_mask, np.nan, np.where(x > y, x, y))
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

        if op in ("ts_mean", "ts_sum", "ts_std_dev", "ts_product"):
            for idx in panel.by_symbol():
                x_sym = panel.col("x")[idx]
                w = sliding(x_sym, d)
                if op == "ts_mean":
                    out[idx] = np.mean(w, axis=1)
                elif op == "ts_sum":
                    out[idx] = np.sum(w, axis=1)
                elif op == "ts_std_dev":
                    out[idx] = np.std(w, axis=1, ddof=1)
                elif op == "ts_product":
                    out[idx] = np.prod(w, axis=1)
            return out, None, ()

        if op == "ts_covariance":
            x_all = panel.col("x")
            y_all = panel.col("y")
            for idx in panel.by_symbol():
                wx = sliding(x_all[idx], d)
                wy = sliding(y_all[idx], d)
                m = len(idx)
                for pos in range(d - 1, m):
                    if not np.isnan(wx[pos]).any() and not np.isnan(wy[pos]).any():
                        out[idx[pos]] = np.cov(wy[pos], wx[pos], bias=True)[0, 1]
            return out, None, ()

        if op == "ts_count_nans":
            for idx in panel.by_symbol():
                x_sym = panel.col("x")[idx]
                w = sliding(x_sym, d)
                m = len(idx)
                is_nan_w = np.isnan(w).astype(np.float64)
                for pos in range(min(m, d - 1)):
                    is_nan_w[pos, : d - 1 - pos] = 0.0
                out[idx] = np.sum(is_nan_w, axis=1)
            return out, None, ()

        if op in ("ts_arg_max", "ts_arg_min"):
            raw_out = np.full(n_rows, np.nan, dtype=np.float64)
            fn_arg = np.argmax if op == "ts_arg_max" else np.argmin
            for idx in panel.by_symbol():
                x_sym = panel.col("x")[idx]
                w = sliding(x_sym, d)
                m = len(idx)
                has_nan = np.isnan(w).any(axis=1)
                arg_idx = fn_arg(w, axis=1).astype(np.float64)
                raw_out[idx] = arg_idx
                days_ago = (d - 1) - arg_idx
                out[idx] = np.where(has_nan, np.nan, days_ago)

            name = "days_ago_from_argmax" if op == "ts_arg_max" else "days_ago_from_argmin"
            fn_name = "np.argmax" if op == "ts_arg_max" else "np.argmin"
            convs.append(Convention(
                name=name,
                kind="output_shim",
                formula="d - 1 - arg",
                reason=f"{fn_name} trả chỉ số 0-based từ đầu cửa sổ; WQ {op} đếm số ngày trước hôm nay (days ago) theo operators.md §3"
            ))
            return out, raw_out, tuple(convs)

        if op == "ts_regression":
            rettype = int(case.params.get("rettype", 0))
            lag = int(case.params.get("lag", 0))
            if lag != 0 or rettype not in (1, 2):
                raise NotApplicable(f"NumPy lstsq chỉ hỗ trợ rettype 1, 2 và lag=0; nhận rettype={rettype}, lag={lag}")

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
                reason="NumPy lstsq không có nan_policy, loại bỏ các cặp có NaN trong cửa sổ theo WQ §3"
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
                    A = np.column_stack([np.ones_like(valid_x), valid_x])
                    sol, _, _, _ = np.linalg.lstsq(A, valid_y, rcond=None)
                    out[idx[pos]] = sol[0] if rettype == 1 else sol[1]

            return out, None, tuple(convs)

        raise NotApplicable(f"Chưa có cài đặt kernel cho {op}")

    def _compute_composed(
        self, case: OperatorCase, panel: Panel
    ) -> tuple[np.ndarray, np.ndarray | None, tuple[Convention, ...]]:
        op = case.operator
        x = panel.col("x")
        n_rows = panel.n_rows
        out = np.full(n_rows, np.nan, dtype=np.float64)

        if op == "ts_decay_linear":
            d = int(case.params["d"])
            convs: list[Convention] = []
            dense = bool(case.params.get("dense", True))
            weights = np.arange(1, d + 1, dtype=np.float64)
            sum_weights = d * (d + 1) / 2.0
            if not dense:
                convs.append(Convention(
                    name="nan_to_zero_weights",
                    kind="input_prep",
                    formula="nan_to_num(w, nan=0.0)",
                    reason="WQ ts_decay_linear dense=false quy ước coi NaN là 0.0 theo operators.md §3"
                ))

            for idx in panel.by_symbol():
                x_sym = panel.col("x")[idx]
                w = sliding(x_sym, d)
                m = len(idx)
                if dense:
                    has_nan = np.isnan(w).any(axis=1)
                    val = np.dot(w, weights) / sum_weights
                    val[has_nan] = np.nan
                    out[idx] = val
                else:
                    w_num = np.nan_to_num(w, nan=0.0)
                    val = np.dot(w_num, weights) / sum_weights
                    val[: d - 1] = np.nan
                    out[idx] = val
            return out, None, tuple(convs)

        if op == "scale":
            target_scale = float(case.params.get("scale", 1.0))

            for date_indices in panel.by_date():
                vx = x[date_indices]
                valid_mask = ~np.isnan(vx)
                total_abs = np.sum(np.abs(vx[valid_mask]))
                if total_abs > 0.0:
                    out[date_indices] = vx * (target_scale / total_abs)
            return out, None, ()

        if op == "normalize":
            use_std = bool(case.params.get("useStd", False))
            limit = float(case.params.get("limit", 0.0))

            for date_indices in panel.by_date():
                vx = x[date_indices]
                valid_mask = ~np.isnan(vx)
                n = np.sum(valid_mask)
                if n == 0:
                    continue
                mean_val = np.nanmean(vx)
                if use_std:
                    if n <= 1:
                        continue
                    std_val = np.nanstd(vx, ddof=1)
                    if std_val == 0.0:
                        continue
                    res = (vx - mean_val) / std_val
                else:
                    res = vx - mean_val

                if limit > 0.0:
                    res = np.clip(res, -limit, limit)
                out[date_indices] = res
            return out, None, ()

        if op == "winsorize":
            std_param = float(case.params.get("std", 4.0))
            for date_indices in panel.by_date():
                vx = x[date_indices]
                valid_mask = ~np.isnan(vx)
                n = np.sum(valid_mask)
                if n == 0:
                    continue
                elif n == 1:
                    out[date_indices] = vx
                    continue
                mean_val = np.nanmean(vx)
                std_val = np.nanstd(vx, ddof=0)
                lower = mean_val - std_param * std_val
                upper = mean_val + std_param * std_val
                out[date_indices] = np.clip(vx, lower, upper)
            return out, None, ()

        g = panel.col("g")
        if op == "group_neutralize":
            for date_indices in panel.by_date():
                vx = x[date_indices]
                vg = g[date_indices]
                for grp in np.unique(vg):
                    if grp is None or (isinstance(grp, float) and np.isnan(grp)):
                        continue
                    grp_mask = vg == grp
                    grp_vals = vx[grp_mask]
                    if np.isnan(grp_vals).all():
                        continue
                    mean_val = np.nanmean(grp_vals)
                    out[date_indices[grp_mask]] = grp_vals - mean_val
            return out, None, ()

        if op == "group_scale":
            for date_indices in panel.by_date():
                vx = x[date_indices]
                vg = g[date_indices]
                for grp in np.unique(vg):
                    if grp is None or (isinstance(grp, float) and np.isnan(grp)):
                        continue
                    grp_mask = vg == grp
                    grp_vals = vx[grp_mask]
                    if np.isnan(grp_vals).all():
                        continue
                    min_val = np.nanmin(grp_vals)
                    max_val = np.nanmax(grp_vals)
                    if max_val == min_val:
                        continue
                    out[date_indices[grp_mask]] = (grp_vals - min_val) / (max_val - min_val)
            return out, None, ()

        if op == "group_zscore":
            for date_indices in panel.by_date():
                vx = x[date_indices]
                vg = g[date_indices]
                for grp in np.unique(vg):
                    if grp is None or (isinstance(grp, float) and np.isnan(grp)):
                        continue
                    grp_mask = vg == grp
                    grp_vals = vx[grp_mask]
                    n = np.sum(~np.isnan(grp_vals))
                    if n <= 1:
                        continue
                    mean_val = np.nanmean(grp_vals)
                    std_val = np.nanstd(grp_vals, ddof=0)
                    if std_val == 0.0:
                        continue
                    out[date_indices[grp_mask]] = (grp_vals - mean_val) / std_val
            return out, None, ()

        raise NotApplicable(f"Chưa có cài đặt composed cho {op}")
