from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

pd.set_option("compute.use_bottleneck", False)

from operator_accuracy.cases import OperatorCase
from operator_accuracy.core import Convention, Level, NotApplicable, SourceOutput
from operator_accuracy.panel import Panel
from operator_accuracy.sources.base import Source

PANDAS_NATIVE_OPS: frozenset[str] = frozenset({
    "ts_mean", "ts_sum", "ts_std_dev", "ts_corr", "ts_delay", "ts_delta",
    "ts_covariance", "densify", "ts_rank", "ts_backfill", "rank",
    "group_mean", "group_rank", "ts_count_nans",
})

PANDAS_COMPOSED_OPS: frozenset[str] = frozenset({
    "ts_zscore", "ts_scale", "ts_av_diff",
    "scale", "normalize", "winsorize",
    "group_neutralize", "group_scale", "group_zscore",
    "bucket",
})


class PandasSource(Source):
    id: str = "pandas"

    def available(self) -> bool:
        return True

    def version(self) -> str:
        return pd.__version__

    def core(self, operator: str) -> str:
        return "pandas-cython"

    def level(self, operator: str) -> Level:
        if operator in PANDAS_NATIVE_OPS:
            return Level.NATIVE
        if operator in PANDAS_COMPOSED_OPS:
            return Level.COMPOSED
        return Level.EXTERNAL

    def supports(self, case: OperatorCase) -> bool:
        op = case.operator
        if op == "ts_backfill":
            k = int(case.params.get("k", 1))
            return k == 1
        if op == "group_mean":
            weight = case.params.get("weight", 1)
            return weight == 1
        return (op in PANDAS_NATIVE_OPS) or (op in PANDAS_COMPOSED_OPS)

    def compute(self, case: OperatorCase, panel: Panel) -> SourceOutput:
        op = case.operator
        if not self.supports(case):
            if op == "group_mean":
                raise NotApplicable("pandas không có trung bình có trọng số theo nhóm; tự ghép = composed, không tính là nguồn")
            raise NotApplicable(f"PandasSource không hỗ trợ ca kiểm thử: {case.case_id}")

        if op in PANDAS_NATIVE_OPS:
            val, raw, convs = self._compute_native(case, panel)
            lvl = Level.NATIVE
        elif op in PANDAS_COMPOSED_OPS:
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

        if op in ("ts_mean", "ts_sum", "ts_std_dev", "ts_delay", "ts_delta", "ts_corr"):
            d = int(case.params["d"])
            x_all = panel.col("x")
            y_all = panel.col("y") if op == "ts_corr" else None

            for idx in panel.by_symbol():
                sx = pd.Series(x_all[idx])
                if op == "ts_mean":
                    out[idx] = sx.rolling(d, min_periods=d).mean().to_numpy()
                elif op == "ts_sum":
                    out[idx] = sx.rolling(d, min_periods=d).sum().to_numpy()
                elif op == "ts_std_dev":
                    out[idx] = sx.rolling(d, min_periods=d).std(ddof=1).to_numpy()
                elif op == "ts_delay":
                    out[idx] = sx.shift(d).to_numpy()
                elif op == "ts_delta":
                    out[idx] = sx.diff(d).to_numpy()
                elif op == "ts_corr":
                    sy = pd.Series(y_all[idx])
                    out[idx] = sx.rolling(d, min_periods=d).corr(sy).to_numpy()

            return out, None, ()

        if op == "ts_covariance":
            d = int(case.params["d"])
            x_all = panel.col("x")
            y_all = panel.col("y")
            raw_out = np.full(n_rows, np.nan, dtype=np.float64)
            convs.append(Convention(
                name="rolling_cov_ddof1_to_ddof0",
                kind="output_shim",
                formula="cov * (n - 1) / n với n <= 1 -> 0.0",
                reason="pandas rolling.cov dùng ddof=1; WQ ts_covariance dùng ddof=0; khi n<=1 trả 0.0 theo operators.md §3"
            ))
            for idx in panel.by_symbol():
                sx = pd.Series(x_all[idx])
                sy = pd.Series(y_all[idx])
                cov_s = sx.rolling(d, min_periods=d).cov(sy)
                raw_cov = cov_s.to_numpy()
                raw_out[idx] = raw_cov

                both_valid = (sx.notna() & sy.notna()).astype(float)
                n_series = both_valid.rolling(d, min_periods=1).sum().to_numpy()

                with np.errstate(divide="ignore", invalid="ignore"):
                    shimmed = np.where(
                        np.isnan(raw_cov),
                        np.nan,
                        np.where(n_series <= 1.0, 0.0, raw_cov * (n_series - 1.0) / n_series),
                    )
                out[idx] = shimmed

            return out, raw_out, tuple(convs)

        if op == "ts_rank":
            d = int(case.params["d"])
            constant = float(case.params.get("constant", 0.0))
            x_all = panel.col("x")
            raw_out = np.full(n_rows, np.nan, dtype=np.float64)
            convs.append(Convention(
                name="rolling_rank_to_unit_interval",
                kind="output_shim",
                formula="(r - 1) / (n - 1) + constant với n <= 1 -> 0.0 + constant",
                reason="pandas rolling.rank trả hạng 1..d; WQ ts_rank chuẩn hoá về [0, 1] + constant theo operators.md §3"
            ))
            for idx in panel.by_symbol():
                sx = pd.Series(x_all[idx])
                r_s = sx.rolling(d, min_periods=d).rank(pct=False)
                r_raw = r_s.to_numpy()
                raw_out[idx] = r_raw

                valid_cnt = sx.notna().astype(float).rolling(d, min_periods=1).sum().to_numpy()

                with np.errstate(divide="ignore", invalid="ignore"):
                    shimmed = np.where(
                        np.isnan(r_raw),
                        np.nan,
                        np.where(valid_cnt <= 1.0, 0.0 + constant, ((r_raw - 1.0) / (valid_cnt - 1.0)) + constant),
                    )
                out[idx] = shimmed

            return out, raw_out, tuple(convs)

        if op == "ts_backfill":
            d = int(case.params["d"])
            k = int(case.params.get("k", 1))
            if k > 1:
                raise NotApplicable(f"pandas ffill chỉ hỗ trợ k=1; nhận k={k}")

            x_all = panel.col("x")
            convs.append(Convention(
                name="ffill_lookback_limit",
                kind="input_prep",
                formula="ffill(limit=d-1)",
                reason="pandas ffill với limit=d-1 giới hạn số bước điền khuyết trong cửa sổ lookback d ngày theo operators.md §3"
            ))
            for idx in panel.by_symbol():
                sx = pd.Series(x_all[idx])
                out[idx] = sx.ffill(limit=max(0, d - 1)).to_numpy()

            return out, None, tuple(convs)

        if op == "ts_count_nans":
            d = int(case.params["d"])
            x_all = panel.col("x")
            raw_out = np.full(n_rows, np.nan, dtype=np.float64)
            convs.append(Convention(
                name="count_to_count_nans",
                kind="output_shim",
                formula="d - count",
                reason="pandas rolling.count đếm số phần tử hợp lệ trong cửa sổ d; WQ ts_count_nans đếm số phần tử NaN theo operators.md §3"
            ))
            for idx in panel.by_symbol():
                sx = pd.Series(x_all[idx])
                cnt = sx.rolling(d, min_periods=1).count()
                raw_out[idx] = cnt.to_numpy()
                w_len = np.minimum(np.arange(1, len(sx) + 1), d)
                out[idx] = w_len - cnt.to_numpy()

            return out, raw_out, tuple(convs)

        if op == "densify":
            g = panel.col("g")
            for date_indices in panel.by_date():
                vg = g[date_indices]
                valid_mask = np.array([
                    val is not None and not (isinstance(val, float) and math.isnan(val))
                    for val in vg
                ])
                if not valid_mask.any():
                    continue
                codes, _ = pd.factorize(vg[valid_mask])
                out[date_indices[valid_mask]] = codes.astype(np.float64)
            return out, None, ()

        if op == "rank":
            x = panel.col("x")
            raw_out = np.full(n_rows, np.nan, dtype=np.float64)
            convs.append(Convention(
                name="rank_to_unit_interval",
                kind="output_shim",
                formula="(r - 1) / (n - 1) với n <= 1 -> 0.0",
                reason="pandas rank(pct=False) trả hạng 1..n; WQ rank chuẩn hoá về [0, 1] theo (r-1)/(n-1) theo operators.md §4"
            ))
            for date_indices in panel.by_date():
                sx = pd.Series(x[date_indices])
                n = int(sx.count())
                if n == 0:
                    continue
                elif n == 1:
                    raw_out[date_indices] = np.where(sx.notna(), 1.0, np.nan)
                    out[date_indices] = np.where(sx.notna(), 0.0, np.nan)
                else:
                    r = sx.rank(pct=False, method="average")
                    raw_out[date_indices] = r.to_numpy()
                    out[date_indices] = ((r - 1.0) / (n - 1.0)).to_numpy()

            return out, raw_out, tuple(convs)

        if op == "group_mean":
            weight_param = case.params.get("weight", 1)
            if weight_param != 1:
                raise NotApplicable("pandas không có trung bình có trọng số theo nhóm; tự ghép = composed, không tính là nguồn")

            x = panel.col("x")
            g = panel.col("g")
            for date_indices in panel.by_date():
                df = pd.DataFrame({"x": x[date_indices], "g": g[date_indices]})
                out[date_indices] = df.groupby("g")["x"].transform("mean").to_numpy()

            return out, None, ()

        if op == "group_rank":
            x = panel.col("x")
            g = panel.col("g")
            raw_out = np.full(n_rows, np.nan, dtype=np.float64)
            convs.append(Convention(
                name="rank_to_unit_interval",
                kind="output_shim",
                formula="(r - 1) / (n - 1) với n <= 1 -> 0.5 (đo BRAIN 2026-09-28, V-24a/b/d)",
                reason="pandas groupby.rank(pct=False) trả hạng 1..n; WQ group_rank chuẩn hoá về [0, 1] theo (r-1)/(n-1) theo operators.md §7"
            ))
            for date_indices in panel.by_date():
                df = pd.DataFrame({"x": x[date_indices], "g": g[date_indices]})
                r = df.groupby("g")["x"].rank(pct=False, method="average")
                cnt = df.groupby("g")["x"].transform("count")
                r_arr = r.to_numpy()
                cnt_arr = cnt.to_numpy()
                with np.errstate(divide="ignore", invalid="ignore"):
                    shimmed = np.where(
                        cnt_arr <= 1,
                        np.where(df["x"].notna(), 0.5, np.nan),
                        (r_arr - 1.0) / (cnt_arr - 1.0),
                    )
                out[date_indices] = shimmed

            return out, raw_out, tuple(convs)

        raise NotApplicable(f"Chưa có cài đặt native cho {op}")

    def _compute_composed(
        self, case: OperatorCase, panel: Panel
    ) -> tuple[np.ndarray, np.ndarray | None, tuple[Convention, ...]]:
        op = case.operator
        n_rows = panel.n_rows
        out = np.full(n_rows, np.nan, dtype=np.float64)

        if op == "ts_zscore":
            d = int(case.params["d"])
            x_all = panel.col("x")
            for idx in panel.by_symbol():
                sx = pd.Series(x_all[idx])
                m = sx.rolling(d, min_periods=d).mean()
                s = sx.rolling(d, min_periods=d).std(ddof=1)
                zs = (sx - m) / s
                zs = zs.where(s > 0.0, np.nan)
                out[idx] = zs.to_numpy()
            return out, None, ()

        if op == "ts_scale":
            d = int(case.params["d"])
            constant = float(case.params.get("constant", 0.0))
            x_all = panel.col("x")
            for idx in panel.by_symbol():
                sx = pd.Series(x_all[idx])
                s_min = sx.rolling(d, min_periods=d).min()
                s_max = sx.rolling(d, min_periods=d).max()
                diff = s_max - s_min
                scaled = ((sx - s_min) / diff) + constant
                scaled = scaled.where(diff > 0.0, np.nan)
                out[idx] = scaled.to_numpy()
            return out, None, ()

        if op == "ts_av_diff":
            d = int(case.params["d"])
            x_all = panel.col("x")
            for idx in panel.by_symbol():
                sx = pd.Series(x_all[idx])
                m = sx.rolling(d, min_periods=1).mean()
                out[idx] = (sx - m).to_numpy()
            return out, None, ()

        if op == "scale":
            target_scale = float(case.params.get("scale", 1.0))
            x = panel.col("x")

            for date_indices in panel.by_date():
                sx = pd.Series(x[date_indices])
                tot_abs = sx.abs().sum()
                if tot_abs > 0.0:
                    out[date_indices] = (sx * (target_scale / tot_abs)).to_numpy()
            return out, None, ()

        if op == "normalize":
            use_std = bool(case.params.get("useStd", False))
            limit = float(case.params.get("limit", 0.0))
            x = panel.col("x")

            for date_indices in panel.by_date():
                sx = pd.Series(x[date_indices])
                n = sx.count()
                if n == 0:
                    continue
                mean_val = sx.mean()
                if use_std:
                    if n <= 1:
                        continue
                    std_val = sx.std(ddof=1)
                    if std_val == 0.0:
                        continue
                    normed = (sx - mean_val) / std_val
                else:
                    normed = sx - mean_val

                if limit > 0.0:
                    normed = normed.clip(-limit, limit)
                out[date_indices] = normed.to_numpy()
            return out, None, ()

        if op == "winsorize":
            std_param = float(case.params.get("std", 4.0))
            x = panel.col("x")

            for date_indices in panel.by_date():
                sx = pd.Series(x[date_indices])
                n = sx.count()
                if n == 0:
                    continue
                elif n == 1:
                    out[date_indices] = sx.to_numpy()
                    continue
                mean_val = sx.mean()
                std_val = sx.std(ddof=0)
                lower = mean_val - std_param * std_val
                upper = mean_val + std_param * std_val
                out[date_indices] = sx.clip(lower, upper).to_numpy()
            return out, None, ()

        if op == "group_neutralize":
            x = panel.col("x")
            g = panel.col("g")
            for date_indices in panel.by_date():
                df = pd.DataFrame({"x": x[date_indices], "g": g[date_indices]})
                grp_mean = df.groupby("g")["x"].transform("mean")
                out[date_indices] = (df["x"] - grp_mean).to_numpy()
            return out, None, ()

        if op == "group_scale":
            x = panel.col("x")
            g = panel.col("g")
            for date_indices in panel.by_date():
                df = pd.DataFrame({"x": x[date_indices], "g": g[date_indices]})
                g_min = df.groupby("g")["x"].transform("min")
                g_max = df.groupby("g")["x"].transform("max")
                diff = g_max - g_min
                scaled = (df["x"] - g_min) / diff
                scaled = scaled.where(diff > 0.0, np.nan)
                out[date_indices] = scaled.to_numpy()
            return out, None, ()

        if op == "group_zscore":
            x = panel.col("x")
            g = panel.col("g")
            for date_indices in panel.by_date():
                df = pd.DataFrame({"x": x[date_indices], "g": g[date_indices]})
                g_mean = df.groupby("g")["x"].transform("mean")
                g_std = df.groupby("g")["x"].transform(lambda col: col.std(ddof=0))
                cnt = df.groupby("g")["x"].transform("count")
                zs = (df["x"] - g_mean) / g_std
                zs = zs.where((g_std > 0.0) & (cnt > 1), np.nan)
                out[date_indices] = zs.to_numpy()
            return out, None, ()

        if op == "bucket":
            x = panel.col("x")
            skip_both = bool(case.params.get("skipBoth", False))
            skip_begin = bool(case.params.get("skipBegin", False)) or skip_both
            skip_end = bool(case.params.get("skipEnd", False)) or skip_both
            nan_group = bool(case.params.get("NaNGroup", False))
            convs = (Convention(
                name="pd_cut_right_closed",
                kind="output_shim",
                formula="pd.cut(x, bins, right=True, labels=False)",
                reason="pandas cut với right=True chia khoảng đóng bên phải theo WQ bucket §6"
            ),)

            is_nested_rank = case.expression.replace(" ", "").startswith("bucket(rank(")

            for date_indices in panel.by_date():
                sx = pd.Series(x[date_indices], index=date_indices)
                if is_nested_rank:
                    cnt = sx.count()
                    if cnt > 1:
                        r = sx.rank(pct=False, method="average")
                        input_s = (r - 1.0) / (cnt - 1.0)
                    elif cnt == 1:
                        input_s = sx.where(sx.isna(), 0.0)
                    else:
                        input_s = sx
                else:
                    input_s = sx

                if "range" in case.params:
                    range_str = str(case.params["range"])
                    parts = [float(s.strip()) for s in range_str.split(",")]
                    start, end, step = parts[0], parts[1], parts[2]
                    num_buckets = int(round((end - start) / step))
                    bins = np.linspace(start, end, num_buckets + 1)

                    cut_res = pd.cut(input_s, bins=bins, right=True, labels=False)
                    res_arr = np.array(cut_res, dtype=np.float64, copy=True)

                    if nan_group:
                        res_arr[input_s.isna()] = float(num_buckets + 1)
                    if skip_begin:
                        res_arr[input_s <= start] = np.nan
                    else:
                        res_arr[input_s <= start] = -1.0
                    if skip_end:
                        res_arr[input_s > end] = np.nan
                    else:
                        res_arr[input_s > end] = float(num_buckets)

                    out[date_indices] = res_arr

                elif "buckets" in case.params:
                    buckets_str = str(case.params["buckets"])
                    boundaries = [float(s.strip()) for s in buckets_str.split(",")]
                    m = len(boundaries)
                    bins = [-np.inf] + boundaries + [np.inf]
                    cut_res = pd.cut(input_s, bins=bins, right=True, labels=False)
                    res_arr = np.array(cut_res, dtype=np.float64, copy=True)
                    if nan_group:
                        res_arr[input_s.isna()] = float(m + 1)
                    if skip_begin:
                        res_arr[res_arr == 0.0] = np.nan
                    if skip_end:
                        res_arr[res_arr == float(m)] = np.nan
                    out[date_indices] = res_arr

            return out, None, convs

        raise NotApplicable(f"Chưa có cài đặt composed cho {op}")
