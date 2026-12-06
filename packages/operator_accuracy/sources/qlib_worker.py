from __future__ import annotations

import json
import os
import sys

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from qlib.data.base import Feature
from qlib.data import ops


class StubFeature(Feature):
    def __init__(self, series: pd.Series):
        self.series = series
        super().__init__("stub")

    def load(self, instrument, start_index, end_index, *args):
        return self.series

    def _load_internal(self, *a):
        return self.series

    def get_longest_back_rolling(self):
        return 0

    def get_extended_window_size(self):
        return 0, 0


def run_worker(tmpdir: str) -> None:
    req_file = os.path.join(tmpdir, "request.json")
    with open(req_file, "r", encoding="utf-8") as f:
        req = json.load(f)

    op_name: str = req["op"]
    args: list = req.get("args", [])
    fields: list[str] = req["fields"]

    input_file = os.path.join(tmpdir, "input.parquet")
    table = pq.read_table(input_file)
    df = table.to_pandas()

    n_rows = len(df)
    out_arr = np.full(n_rows, np.nan, dtype=np.float64)

    for sym, group in df.groupby("security_id", sort=False):
        idx = group.index
        n_elem = len(group)

        if len(fields) == 1:
            feat = StubFeature(group[fields[0]])
            op_cls = getattr(ops, op_name)
            op_obj = op_cls(feat, *args)
        elif len(fields) == 2:
            feat_left = StubFeature(group[fields[0]])
            feat_right = StubFeature(group[fields[1]])
            op_cls = getattr(ops, op_name)
            op_obj = op_cls(feat_left, feat_right, *args)
        else:
            raise ValueError(f"Số lượng trường không được hỗ trợ: {fields}")

        res = op_obj.load(str(sym), 0, n_elem - 1)
        if hasattr(res, "to_numpy"):
            vals = res.to_numpy(dtype=np.float64, copy=True)
        else:
            vals = np.asarray(res, dtype=np.float64)
        out_arr[idx] = vals

    out_table = pa.Table.from_arrays([pa.array(out_arr, type=pa.float64())], names=["value"])
    output_file = os.path.join(tmpdir, "output.parquet")
    pq.write_table(out_table, output_file)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m operator_accuracy.sources.qlib_worker <tmpdir>", file=sys.stderr)
        sys.exit(1)
    run_worker(sys.argv[1])
