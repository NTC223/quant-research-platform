from __future__ import annotations

import math
from typing import Any

import numpy as np

try:
    import bottleneck as bn
    HAS_BOTTLENECK = True
except ImportError:
    bn = None
    HAS_BOTTLENECK = False

from operator_accuracy.cases import OperatorCase
from operator_accuracy.core import Convention, Level, NotApplicable, SourceOutput
from operator_accuracy.panel import Panel
from operator_accuracy.sources.base import Source

BOTTLENECK_NATIVE_OPS: frozenset[str] = frozenset({
    "ts_mean", "ts_sum", "ts_std_dev", "ts_arg_max", "ts_arg_min", "ts_rank", "ts_backfill",
})

BOTTLENECK_COMPOSED_OPS: frozenset[str] = frozenset({
    "ts_zscore", "ts_scale",
})


class BottleneckSource(Source):
    id: str = "bottleneck"

    def available(self) -> bool:
        return HAS_BOTTLENECK

    def version(self) -> str:
        return bn.__version__ if HAS_BOTTLENECK else ""

    def core(self, operator: str) -> str:
        return "bottleneck-c"

    def level(self, operator: str) -> Level:
        if operator in BOTTLENECK_NATIVE_OPS:
            return Level.NATIVE
        if operator in BOTTLENECK_COMPOSED_OPS:
            return Level.COMPOSED
        return Level.EXTERNAL

    def supports(self, case: OperatorCase) -> bool:
        if not HAS_BOTTLENECK:
            return False
        op = case.operator
        if op == "ts_backfill":
            k = int(case.params.get("k", 1))
            return k == 1
        return (op in BOTTLENECK_NATIVE_OPS) or (op in BOTTLENECK_COMPOSED_OPS)

    def compute(self, case: OperatorCase, panel: Panel) -> SourceOutput:
        if not HAS_BOTTLENECK:
            raise NotApplicable("Thư viện bottleneck chưa được cài đặt trong môi trường")

        op = case.operator
        if not self.supports(case):
            raise NotApplicable(f"BottleneckSource không hỗ trợ ca kiểm thử: {case.case_id}")

        if op in BOTTLENECK_NATIVE_OPS:
            val, raw, convs = self._compute_native(case, panel)
            lvl = Level.NATIVE
        elif op in BOTTLENECK_COMPOSED_OPS:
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
        convs: list[Convention] = []
        x_all = panel.col("x")

        if op == "ts_mean":
            for idx in panel.by_symbol():
                out[idx] = bn.move_mean(x_all[idx], window=d, min_count=d)
            return out, None, ()

        if op == "ts_sum":
            for idx in panel.by_symbol():
                out[idx] = bn.move_sum(x_all[idx], window=d, min_count=d)
            return out, None, ()

        if op == "ts_std_dev":
            for idx in panel.by_symbol():
                out[idx] = bn.move_std(x_all[idx], window=d, min_count=d, ddof=1)
            return out, None, ()

        if op == "ts_arg_max":
            for idx in panel.by_symbol():
                out[idx] = bn.move_argmax(x_all[idx], window=d, min_count=d)
            return out, None, ()

        if op == "ts_arg_min":
            for idx in panel.by_symbol():
                out[idx] = bn.move_argmin(x_all[idx], window=d, min_count=d)
            return out, None, ()

        if op == "ts_rank":
            constant = float(case.params.get("constant", 0.0))
            raw_out = np.full(n_rows, np.nan, dtype=np.float64)
            convs.append(Convention(
                name="move_rank_to_unit_interval",
                kind="output_shim",
                formula="(r + 1) / 2 + constant",
                reason="bottleneck move_rank trả hạng trong khoảng [-1, 1]; WQ ts_rank chuẩn hoá về [0, 1] + constant theo operators.md §3"
            ))
            for idx in panel.by_symbol():
                xs = x_all[idx]
                r = bn.move_rank(xs, window=d, min_count=d)
                raw_out[idx] = r
                out[idx] = np.where(d <= 1, 0.0 + constant, ((r + 1.0) / 2.0) + constant)
            return out, raw_out, tuple(convs)

        if op == "ts_backfill":
            k = int(case.params.get("k", 1))
            if k > 1:
                raise NotApplicable(f"bottleneck push chỉ hỗ trợ k=1; nhận k={k}")

            convs.append(Convention(
                name="push_lookback_limit",
                kind="input_prep",
                formula="push(x, n=d-1)",
                reason="bottleneck push với n=d-1 giới hạn số bước điền khuyết trong cửa sổ lookback d ngày theo operators.md §3"
            ))
            for idx in panel.by_symbol():
                xs = x_all[idx]
                out[idx] = bn.push(xs, n=max(0, d - 1))
            return out, None, tuple(convs)

        raise NotApplicable(f"Chưa có cài đặt native cho {op}")

    def _compute_composed(
        self, case: OperatorCase, panel: Panel
    ) -> tuple[np.ndarray, np.ndarray | None, tuple[Convention, ...]]:
        op = case.operator
        d = int(case.params["d"])
        n_rows = panel.n_rows
        out = np.full(n_rows, np.nan, dtype=np.float64)
        x_all = panel.col("x")

        if op == "ts_zscore":
            for idx in panel.by_symbol():
                xs = x_all[idx]
                if d <= 1:
                    continue
                m = bn.move_mean(xs, window=d, min_count=d)
                s = bn.move_std(xs, window=d, min_count=d, ddof=1)
                zs = np.where(s > 0.0, (xs - m) / s, np.nan)
                out[idx] = zs
            return out, None, ()

        if op == "ts_scale":
            constant = float(case.params.get("constant", 0.0))
            for idx in panel.by_symbol():
                xs = x_all[idx]
                smin = bn.move_min(xs, window=d, min_count=d)
                smax = bn.move_max(xs, window=d, min_count=d)
                diff = smax - smin
                scaled = np.where(diff > 0.0, ((xs - smin) / diff) + constant, np.nan)
                out[idx] = scaled
            return out, None, ()

        raise NotApplicable(f"Chưa có cài đặt composed cho {op}")
