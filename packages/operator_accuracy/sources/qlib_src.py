from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from operator_accuracy.cases import OperatorCase
from operator_accuracy.core import Convention, Level, NotApplicable, SourceOutput
from operator_accuracy.panel import Panel
from operator_accuracy.sources.base import Source

ENTITY_KEY = "security_id"

REPO_ROOT = Path(__file__).resolve().parents[3]
QLIB_PYTHON = REPO_ROOT / ".venv-qlib" / "bin" / "python"

_AVAILABILITY_CACHE: dict[str, bool] = {}
_VERSION_CACHE: dict[str, str] = {}

CONV_MIN_PERIODS = Convention(
    name="mask_min_periods_d",
    kind="output_shim",
    formula="nan if n < d else out",
    reason="Mọi toán tử rolling của Qlib dùng min_periods=1; WQ yêu cầu cửa sổ đủ d quan sát hợp lệ (n < d -> NaN)",
)

CONV_RANK = Convention(
    name="percentile_to_unit_interval",
    kind="output_shim",
    formula="(p * n - 1) / (n - 1) + constant với n <= 1 -> 0.0 + constant",
    reason="Qlib Rank trả về percentile (hạng / n); WQ ts_rank chuẩn hoá về [0, 1] + constant theo WorldQuant_BRAIN_Operators.md §3",
)

CONV_IDX_TO_DAYS_AGO = Convention(
    name="idx_to_days_ago",
    kind="output_shim",
    formula="n - idx",
    reason="Qlib IdxMax/IdxMin trả chỉ số 1..n từ đầu cửa sổ; WQ ts_arg_max/min tính số ngày trước hôm nay (n - idx)",
)

CONV_CORR_ZERO_STD = Convention(
    name="qlib_corr_zero_std_mask",
    kind="output_shim",
    formula="nan nếu n < d; NaN do Qlib tự đặt khi std lăn ≈ 0 được giữ nguyên (không shim)",
    reason="Qlib Corr đặt NaN khi std lăn ≈ 0 (atol 2e-5) theo mã nguồn qlib/data/ops.py và cần mặt nạ n < d",
)

QLIB_SUPPORTED_OPS: frozenset[str] = frozenset({
    "ts_mean", "ts_sum", "ts_std_dev", "ts_delay", "ts_delta",
    "ts_rank", "ts_arg_max", "ts_arg_min", "ts_corr", "ts_covariance",
    "ts_decay_linear", "ts_regression",
})


class QlibSource(Source):
    id: str = "qlib"

    def available(self) -> bool:
        py_path = Path(QLIB_PYTHON)
        key = str(py_path.resolve()) if py_path.exists() else str(py_path)
        if key in _AVAILABILITY_CACHE:
            return _AVAILABILITY_CACHE[key]

        if not py_path.exists() or not os.access(py_path, os.X_OK):
            _AVAILABILITY_CACHE[key] = False
            return False

        try:
            res = subprocess.run(
                [str(py_path), "-c", "import qlib"],
                capture_output=True,
                timeout=10,
            )
            is_avail = (res.returncode == 0)
        except Exception:
            is_avail = False

        _AVAILABILITY_CACHE[key] = is_avail
        return is_avail

    def version(self) -> str:
        if not self.available():
            return ""
        py_path = Path(QLIB_PYTHON)
        key = str(py_path.resolve())
        if key in _VERSION_CACHE:
            return _VERSION_CACHE[key]

        try:
            res = subprocess.run(
                [str(py_path), "-c", "import qlib; print(qlib.__version__)"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            ver = res.stdout.strip()
        except Exception:
            ver = ""

        _VERSION_CACHE[key] = ver
        return ver

    def core(self, operator: str) -> str:
        if operator == "ts_regression":
            return "qlib-cython"
        if operator in ("ts_arg_max", "ts_arg_min", "ts_decay_linear"):
            return "numpy-c"
        return "pandas-cython"

    def level(self, operator: str) -> Level:
        if operator in QLIB_SUPPORTED_OPS:
            return Level.NATIVE
        return Level.EXTERNAL

    def supports(self, case: OperatorCase) -> bool:
        if not self.available():
            return False

        op = case.operator
        if op not in QLIB_SUPPORTED_OPS:
            return False

        if op == "ts_decay_linear":
            dense = bool(case.params.get("dense", True))
            return not dense

        if op == "ts_regression":
            expr = case.expression
            prefix = "ts_regression("
            if prefix not in expr:
                return False
            call_str = expr[expr.find(prefix) + len(prefix) : expr.rfind(")")]
            args = [a.strip() for a in call_str.split(",")]
            arg_x = args[1] if len(args) > 1 else ""
            lag = int(case.params.get("lag", 0))
            rettype = int(case.params.get("rettype", 0))
            if arg_x != "x_t" or lag != 0:
                return False
            return rettype in (0, 2, 6)

        return True

    def compute(self, case: OperatorCase, panel: Panel) -> SourceOutput:
        if not self.available():
            raise NotApplicable("Môi trường .venv-qlib chưa sẵn sàng hoặc pyqlib chưa được cài đặt")

        op = case.operator
        if not self.supports(case):
            if op == "ts_regression":
                expr = case.expression
                prefix = "ts_regression("
                call_str = expr[expr.find(prefix) + len(prefix) : expr.rfind(")")] if prefix in expr else ""
                args = [a.strip() for a in call_str.split(",")]
                arg_x = args[1] if len(args) > 1 else ""
                rettype = int(case.params.get("rettype", 0))
                if arg_x != "x_t":
                    raise NotApplicable(f"Qlib chỉ hỗ trợ hồi quy theo thời gian x_t, nhận biến: {arg_x}")
                if rettype not in (0, 2, 6):
                    raise NotApplicable(f"Qlib chỉ hỗ trợ rettype 0 (Resi), 2 (Slope), 6 (Rsquare); nhận rettype={rettype}")
            raise NotApplicable(f"QlibSource không hỗ trợ ca kiểm thử: {case.case_id}")

        d = int(case.params["d"])
        
        if op == "ts_mean":
            qlib_op = "Mean"
            args_list = [d]
            fields = ["x"]
        elif op == "ts_sum":
            qlib_op = "Sum"
            args_list = [d]
            fields = ["x"]
        elif op == "ts_std_dev":
            qlib_op = "Std"
            args_list = [d]
            fields = ["x"]
        elif op == "ts_delay":
            qlib_op = "Ref"
            args_list = [d]
            fields = ["x"]
        elif op == "ts_delta":
            qlib_op = "Delta"
            args_list = [d]
            fields = ["x"]
        elif op == "ts_rank":
            qlib_op = "Rank"
            args_list = [d]
            fields = ["x"]
        elif op == "ts_arg_max":
            qlib_op = "IdxMax"
            args_list = [d]
            fields = ["x"]
        elif op == "ts_arg_min":
            qlib_op = "IdxMin"
            args_list = [d]
            fields = ["x"]
        elif op == "ts_decay_linear":
            qlib_op = "WMA"
            args_list = [d]
            fields = ["x"]
        elif op == "ts_corr":
            qlib_op = "Corr"
            args_list = [d]
            fields = ["x", "y"]
        elif op == "ts_covariance":
            qlib_op = "Cov"
            args_list = [d]
            fields = ["y", "x"]
        elif op == "ts_regression":
            rettype = int(case.params.get("rettype", 0))
            if rettype == 0:
                qlib_op = "Resi"
            elif rettype == 2:
                qlib_op = "Slope"
            elif rettype == 6:
                qlib_op = "Rsquare"
            else:
                raise NotApplicable(f"Qlib không hỗ trợ rettype={rettype}")
            args_list = [d]
            fields = ["y"]
        else:
            raise NotApplicable(f"Không tìm thấy ánh xạ Qlib cho {op}")

        with tempfile.TemporaryDirectory() as tmpdir:
            req_data = {
                "op": qlib_op,
                "args": args_list,
                "fields": fields,
                "N": d,
            }
            with open(os.path.join(tmpdir, "request.json"), "w", encoding="utf-8") as f:
                json.dump(req_data, f)

            cols_to_write = [ENTITY_KEY] + [f for f in fields if f != ENTITY_KEY]
            sub_frame = panel.frame.select(cols_to_write)
            pq.write_table(sub_frame.to_arrow(), os.path.join(tmpdir, "input.parquet"))

            env = os.environ.copy()
            env["PYTHONPATH"] = "packages"
            cmd = [str(QLIB_PYTHON), "-m", "operator_accuracy.sources.qlib_worker", tmpdir]
            proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=600)
            if proc.returncode != 0:
                raise RuntimeError(f"Qlib worker thất bại (mã {proc.returncode}):\n{proc.stderr}")

            out_table = pq.read_table(os.path.join(tmpdir, "output.parquet"))
            raw_val = out_table.column("value").to_numpy().copy()

        val = raw_val.copy()
        convs: list[Convention] = []

        if op in ("ts_delay", "ts_delta", "ts_decay_linear"):
            return SourceOutput(
                value=val,
                raw=None,
                conventions=(),
                level=Level.NATIVE,
                core=self.core(op),
            )

        if len(fields) == 1:
            col_data = panel.col(fields[0])
        else:
            c0 = panel.col(fields[0])
            c1 = panel.col(fields[1])
            col_data = np.where(~np.isnan(c0) & ~np.isnan(c1), 1.0, np.nan)

        n_arr = np.full(panel.n_rows, np.nan, dtype=np.float64)
        for sym_idx in panel.by_symbol():
            sub_s = pd.Series(col_data[sym_idx])
            n_arr[sym_idx] = sub_s.notna().astype(float).rolling(d, min_periods=1).sum().to_numpy()

        convs.append(CONV_MIN_PERIODS)
        val = np.where(n_arr < d, np.nan, val)

        with np.errstate(divide="ignore", invalid="ignore"):
            if op == "ts_rank":
                convs.append(CONV_RANK)
                constant = float(case.params.get("constant", 0.0))
                val = np.where(
                    np.isnan(val),
                    np.nan,
                    np.where(n_arr <= 1.0, 0.0 + constant, ((val * n_arr - 1.0) / (n_arr - 1.0)) + constant),
                )
            elif op in ("ts_arg_max", "ts_arg_min"):
                convs.append(CONV_IDX_TO_DAYS_AGO)
                val = np.where(np.isnan(val), np.nan, n_arr - val)
            elif op == "ts_corr":
                convs.append(CONV_CORR_ZERO_STD)

        return SourceOutput(
            value=val,
            raw=raw_val,
            conventions=tuple(convs),
            level=Level.NATIVE,
            core=self.core(op),
        )
