from __future__ import annotations

import math
from typing import Any

import numpy as np

try:
    import statsmodels.api as sm
    HAS_STATSMODELS = True
except ImportError:
    sm = None
    HAS_STATSMODELS = False

from operator_accuracy.cases import OperatorCase
from operator_accuracy.core import Convention, Level, NotApplicable, SourceOutput
from operator_accuracy.panel import Panel
from operator_accuracy.sources.base import Source

STATSMODELS_KERNEL_OPS: frozenset[str] = frozenset({
    "ts_regression",
})


class StatsmodelsSource(Source):
    id: str = "statsmodels"

    def available(self) -> bool:
        return HAS_STATSMODELS

    def version(self) -> str:
        return sm.__version__ if HAS_STATSMODELS else ""

    def core(self, operator: str) -> str:
        return "statsmodels"

    def level(self, operator: str) -> Level:
        if operator in STATSMODELS_KERNEL_OPS:
            return Level.KERNEL
        return Level.EXTERNAL

    def supports(self, case: OperatorCase) -> bool:
        if not HAS_STATSMODELS:
            return False
        op = case.operator
        if op != "ts_regression":
            return False
        lag = int(case.params.get("lag", 0))
        rettype = int(case.params.get("rettype", 0))
        return lag == 0 and (0 <= rettype <= 9)

    def compute(self, case: OperatorCase, panel: Panel) -> SourceOutput:
        if not HAS_STATSMODELS:
            raise NotApplicable("Thư viện statsmodels chưa được cài đặt trong môi trường")

        op = case.operator
        if not self.supports(case):
            raise NotApplicable(f"StatsmodelsSource không hỗ trợ ca kiểm thử: {case.case_id}")

        if op in STATSMODELS_KERNEL_OPS:
            val, raw, convs = self._compute_kernel(case, panel)
            lvl = Level.KERNEL
        else:
            raise NotApplicable(f"Không tìm thấy router cho {op}")

        return SourceOutput(
            value=val,
            raw=raw,
            conventions=convs,
            level=lvl,
            core=self.core(op),
        )

    def _compute_kernel(
        self, case: OperatorCase, panel: Panel
    ) -> tuple[np.ndarray, np.ndarray | None, tuple[Convention, ...]]:
        op = case.operator
        d = int(case.params["d"])
        rettype = int(case.params.get("rettype", 0))
        n_rows = panel.n_rows
        out = np.full(n_rows, np.nan, dtype=np.float64)

        expr = case.expression
        prefix = "ts_regression("
        call_str = expr[expr.find(prefix) + len(prefix) : expr.rfind(")")]
        args = [a.strip() for a in call_str.split(",")]
        arg_y, arg_x = args[0], args[1]
        col_y = panel.col(arg_y) if arg_y in panel.frame.columns else panel.col("y")
        col_x = panel.col(arg_x) if arg_x in panel.frame.columns else panel.col("x")

        convs = [
            Convention(
                name="drop_nan_pairs",
                kind="input_prep",
                formula="pairs[~isnan(x) & ~isnan(y)]",
                reason="statsmodels OLS yêu cầu dữ liệu không chứa NaN trong cửa sổ; loại bỏ các cặp có NaN theo WQ §3"
            )
        ]

        for sym_idx in panel.by_symbol():
            m = len(sym_idx)
            for pos in range(m):
                start = max(0, pos - d + 1)
                wy = col_y[sym_idx[start : pos + 1]]
                wx = col_x[sym_idx[start : pos + 1]]
                mask = (~np.isnan(wx)) & (~np.isnan(wy))
                vx = wx[mask]
                vy = wy[mask]
                n = len(vx)

                if n < 2 or (rettype in (7, 8, 9) and n < 3) or np.all(vx == vx[0]):
                    continue

                X = sm.add_constant(vx)
                try:
                    res = sm.OLS(vy, X).fit()
                except (ValueError, np.linalg.LinAlgError):
                    continue

                today_x = col_x[sym_idx[pos]]
                today_y = col_y[sym_idx[pos]]

                if rettype == 0:
                    if np.isnan(today_x) or np.isnan(today_y):
                        continue
                    fitted = res.params[0] + res.params[1] * today_x
                    out[sym_idx[pos]] = today_y - fitted
                elif rettype == 1:
                    out[sym_idx[pos]] = res.params[0]
                elif rettype == 2:
                    out[sym_idx[pos]] = res.params[1]
                elif rettype == 3:
                    if np.isnan(today_x):
                        continue
                    out[sym_idx[pos]] = res.params[0] + res.params[1] * today_x
                elif rettype == 4:
                    out[sym_idx[pos]] = res.ssr
                elif rettype == 5:
                    out[sym_idx[pos]] = res.centered_tss
                elif rettype == 6:
                    out[sym_idx[pos]] = max(0.0, res.rsquared) if res.centered_tss > 0.0 else 0.0
                elif rettype == 7:
                    out[sym_idx[pos]] = res.mse_resid
                elif rettype == 8:
                    out[sym_idx[pos]] = res.bse[1]
                elif rettype == 9:
                    out[sym_idx[pos]] = res.bse[0]

        return out, None, tuple(convs)
