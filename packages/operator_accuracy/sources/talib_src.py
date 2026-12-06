from __future__ import annotations

import math
from typing import Any

import numpy as np

try:
    import talib
    HAS_TALIB = True
except ImportError:
    talib = None
    HAS_TALIB = False

from operator_accuracy.cases import OperatorCase
from operator_accuracy.core import Convention, Level, NotApplicable, SourceOutput
from operator_accuracy.panel import Panel
from operator_accuracy.sources.base import Source

TALIB_NATIVE_OPS: frozenset[str] = frozenset({
    "ts_mean", "ts_sum", "ts_std_dev", "ts_corr", "ts_decay_linear",
    "ts_delta", "ts_arg_max", "ts_arg_min", "ts_regression",
})

TALIB_COMPOSED_OPS: frozenset[str] = frozenset({
    "ts_scale",
})


class TalibSource(Source):
    id: str = "talib"

    def available(self) -> bool:
        return HAS_TALIB

    def version(self) -> str:
        return talib.__version__ if HAS_TALIB else ""

    def core(self, operator: str) -> str:
        return "talib-c"

    def level(self, operator: str) -> Level:
        if operator in TALIB_NATIVE_OPS:
            return Level.NATIVE
        if operator in TALIB_COMPOSED_OPS:
            return Level.COMPOSED
        return Level.EXTERNAL

    def supports(self, case: OperatorCase) -> bool:
        if not HAS_TALIB:
            return False
        op = case.operator
        if op == "ts_decay_linear":
            dense = bool(case.params.get("dense", True))
            return not dense
        if op == "ts_regression":
            expr = case.expression
            prefix = "ts_regression("
            call_str = expr[expr.find(prefix) + len(prefix) : expr.rfind(")")]
            args = [a.strip() for a in call_str.split(",")]
            arg_x = args[1] if len(args) > 1 else ""
            lag = int(case.params.get("lag", 0))
            rettype = int(case.params.get("rettype", 0))
            if arg_x != "x_t" or lag != 0:
                return False
            if rettype == 1:
                return False
            return rettype in (0, 2, 3)
        return (op in TALIB_NATIVE_OPS) or (op in TALIB_COMPOSED_OPS)

    def compute(self, case: OperatorCase, panel: Panel) -> SourceOutput:
        if not HAS_TALIB:
            raise NotApplicable("Thư viện TA-Lib chưa được cài đặt trong môi trường")

        op = case.operator
        if not self.supports(case):
            if op == "ts_regression":
                rettype = int(case.params.get("rettype", 0))
                if rettype == 1:
                    raise NotApplicable("TA-Lib LINEARREG_INTERCEPT lệch gốc toạ độ (spec §3.3)")
            raise NotApplicable(f"TalibSource không hỗ trợ ca kiểm thử: {case.case_id}")

        if op in TALIB_NATIVE_OPS:
            val, raw, convs = self._compute_native(case, panel)
            lvl = Level.NATIVE
        elif op in TALIB_COMPOSED_OPS:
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
        d = int(case.params["d"])
        n_rows = panel.n_rows
        out = np.full(n_rows, np.nan, dtype=np.float64)
        raw_out: np.ndarray | None = None
        convs: list[Convention] = [
            Convention(
                name="segment_nan_free",
                kind="input_prep",
                formula="slice into contiguous non-NaN segments",
                reason="TA-Lib coi một NaN là làm NaN toàn bộ phần sau chuỗi (spec §3.3); cắt chuỗi thành các đoạn liên tục không NaN"
            )
        ]

        if op == "ts_std_dev":
            convs.append(Convention(
                name="stddev_ddof0_to_ddof1",
                kind="output_shim",
                formula="STDDEV(nbdev=1) * sqrt(d / (d - 1))",
                reason="TA-Lib STDDEV chỉ hỗ trợ độ lệch chuẩn dân số (ddof=0), không có tham "
                       "số chọn ddof=1; nhân sqrt(d/(d-1)) để quy đổi sang mẫu (ddof=1) khớp WQ "
                       "ts_std_dev đo trên BRAIN 2026-09-29 (V-40/V-41)"
            ))

        if op in ("ts_arg_max", "ts_arg_min"):
            raw_out = np.full(n_rows, np.nan, dtype=np.float64)
            shim_name = "days_ago_from_maxindex" if op == "ts_arg_max" else "days_ago_from_minindex"
            fn_name = "MAXINDEX" if op == "ts_arg_max" else "MININDEX"
            convs.append(Convention(
                name=shim_name,
                kind="output_shim",
                formula="i - idx",
                reason=f"TA-Lib {fn_name} trả chỉ số tuyệt đối trong mảng (0 trong warm-up); WQ {op} đếm số ngày trước hôm nay (days ago) theo operators.md §3"
            ))

        if op == "ts_regression":
            rettype = int(case.params.get("rettype", 0))
            if rettype == 0:
                raw_out = np.full(n_rows, np.nan, dtype=np.float64)
                convs.append(Convention(
                    name="residual_from_linearreg",
                    kind="output_shim",
                    formula="y - LINEARREG(y)",
                    reason="TA-Lib LINEARREG tính giá trị khớp y_hat tại t; residual = y - y_hat theo WQ ts_regression rettype=0"
                ))

        x_all = panel.col("x")
        y_all = panel.col("y") if "y" in panel.frame.columns else None

        for sym_idx in panel.by_symbol():
            xs = x_all[sym_idx]
            ys = y_all[sym_idx] if y_all is not None else None
            m = len(xs)

            if op == "ts_corr":
                valid_mask = (~np.isnan(xs)) & (~np.isnan(ys))
            elif op == "ts_regression":
                valid_mask = ~np.isnan(ys)
            else:
                valid_mask = ~np.isnan(xs)

            pos = 0
            while pos < m:
                if not valid_mask[pos]:
                    pos += 1
                    continue
                start = pos
                while pos < m and valid_mask[pos]:
                    pos += 1
                end = pos

                if end - start < d:
                    continue

                seg_x = xs[start:end]
                seg_y = ys[start:end] if ys is not None else None
                seg_out: np.ndarray | None = None

                if op == "ts_mean":
                    seg_out = talib.SMA(seg_x, timeperiod=d)
                elif op == "ts_sum":
                    seg_out = talib.SUM(seg_x, timeperiod=d)
                elif op == "ts_std_dev":
                    seg_out = talib.STDDEV(seg_x, timeperiod=d, nbdev=1) * math.sqrt(d / (d - 1)) if d > 1 else np.full(len(seg_x), np.nan)
                elif op == "ts_corr":
                    seg_out = talib.CORREL(seg_x, seg_y, timeperiod=d)
                elif op == "ts_decay_linear":
                    seg_out = talib.WMA(seg_x, timeperiod=d)
                elif op == "ts_delta":
                    seg_out = talib.MOM(seg_x, timeperiod=d)
                elif op == "ts_arg_max":
                    seg_idx = talib.MAXINDEX(seg_x, timeperiod=d).astype(np.float64)
                    raw_out[sym_idx[start:end]] = seg_idx
                    pos_arr = np.arange(len(seg_x), dtype=np.float64)
                    seg_out = np.where(pos_arr < d - 1, np.nan, pos_arr - seg_idx)
                elif op == "ts_arg_min":
                    seg_idx = talib.MININDEX(seg_x, timeperiod=d).astype(np.float64)
                    raw_out[sym_idx[start:end]] = seg_idx
                    pos_arr = np.arange(len(seg_x), dtype=np.float64)
                    seg_out = np.where(pos_arr < d - 1, np.nan, pos_arr - seg_idx)
                elif op == "ts_regression":
                    rettype = int(case.params.get("rettype", 0))
                    if rettype == 2:
                        seg_out = talib.LINEARREG_SLOPE(seg_y, timeperiod=d)
                    elif rettype == 3:
                        seg_out = talib.LINEARREG(seg_y, timeperiod=d)
                    elif rettype == 0:
                        fitted = talib.LINEARREG(seg_y, timeperiod=d)
                        raw_out[sym_idx[start:end]] = fitted
                        seg_out = seg_y - fitted

                if seg_out is not None:
                    out[sym_idx[start:end]] = seg_out

        return out, raw_out, tuple(convs)

    def _compute_composed(
        self, case: OperatorCase, panel: Panel
    ) -> tuple[np.ndarray, np.ndarray | None, tuple[Convention, ...]]:
        op = case.operator
        d = int(case.params["d"])
        n_rows = panel.n_rows
        out = np.full(n_rows, np.nan, dtype=np.float64)
        convs: list[Convention] = [
            Convention(
                name="segment_nan_free",
                kind="input_prep",
                formula="slice into contiguous non-NaN segments",
                reason="TA-Lib coi một NaN là làm NaN toàn bộ phần sau chuỗi (spec §3.3); cắt chuỗi thành các đoạn liên tục không NaN"
            )
        ]
        x_all = panel.col("x")

        if op == "ts_scale":
            constant = float(case.params.get("constant", 0.0))
            for sym_idx in panel.by_symbol():
                xs = x_all[sym_idx]
                m = len(xs)
                valid_mask = ~np.isnan(xs)

                pos = 0
                while pos < m:
                    if not valid_mask[pos]:
                        pos += 1
                        continue
                    start = pos
                    while pos < m and valid_mask[pos]:
                        pos += 1
                    end = pos

                    if end - start < d:
                        continue

                    seg_x = xs[start:end]
                    smin = talib.MIN(seg_x, timeperiod=d)
                    smax = talib.MAX(seg_x, timeperiod=d)
                    diff = smax - smin
                    seg_out = np.where(diff > 0.0, ((seg_x - smin) / diff) + constant, np.nan)
                    out[sym_idx[start:end]] = seg_out

            return out, None, tuple(convs)

        raise NotApplicable(f"Chưa có cài đặt composed cho {op}")
