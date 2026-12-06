from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from operator_accuracy.cases import OperatorCase
from operator_accuracy.core import Level, NotApplicable, SourceOutput
from operator_accuracy.panel import Panel
from operator_accuracy.sources.base import Source

ENTITY_KEY = "security_id"

DEFAULT_BRAIN_CSV = Path("docs/operator-audit/brain_measurements.csv")


class BrainSource(Source):
    id = "wq_brain"

    def __init__(self, csv_path: Path | str | None = None) -> None:
        if csv_path is not None:
            self._csv_path = Path(csv_path)
        else:
            p = DEFAULT_BRAIN_CSV
            if not p.exists():
                repo_root = Path(__file__).resolve().parents[3]
                p = repo_root / "docs" / "operator-audit" / "brain_measurements.csv"
            self._csv_path = p
        self._df: pl.DataFrame | None = None

    def available(self) -> bool:
        return self._csv_path.exists()

    def _load_df(self) -> pl.DataFrame | None:
        if self._df is not None:
            return self._df
        if not self.available():
            return None
        try:
            self._df = pl.read_csv(self._csv_path)
            return self._df
        except Exception:
            return None

    def version(self) -> str:
        if not self.available():
            return ""
        df = self._load_df()
        if df is not None and "measured_on" in df.columns and len(df) > 0:
            val = df["measured_on"].drop_nulls().max()
            if val is not None:
                return str(val)
        return "manual"

    def supports(self, case: OperatorCase) -> bool:
        if not self.available():
            return False
        df = self._load_df()
        if df is None or len(df) == 0:
            return False
        if "expression" not in df.columns:
            return False
        matches = df.filter(pl.col("expression") == case.expression)
        return len(matches) > 0

    def level(self, operator: str) -> Level:
        return Level.EXTERNAL

    def core(self, operator: str) -> str:
        return "wq-brain"

    def compute(self, case: OperatorCase, panel: Panel) -> SourceOutput:
        if not self.supports(case):
            raise NotApplicable(f"Không có số đo BRAIN cho biểu thức: {case.expression}")

        df = self._load_df()
        if df is None:
            raise NotApplicable("Không thể đọc dữ liệu brain_measurements.csv")

        matching = df.filter(pl.col("expression") == case.expression)
        if len(matching) == 0:
            raise NotApplicable(f"Không có số đo BRAIN cho biểu thức: {case.expression}")

        arr = np.full(panel.n_rows, np.nan, dtype=np.float64)

        date_col = panel.frame["date"]
        sym_col = panel.frame[ENTITY_KEY]
        lookup: dict[tuple[str, str], int] = {}
        for idx in range(panel.n_rows):
            d_str = str(date_col[idx])
            s_str = str(sym_col[idx])
            lookup[(d_str, s_str)] = idx

        for row in matching.iter_rows(named=True):
            d_val = str(row.get("date", ""))
            s_val = str(row.get("symbol", ""))
            key = (d_val, s_val)
            if key in lookup:
                val = row.get("value")
                if val is not None:
                    arr[lookup[key]] = float(val)

        return SourceOutput(
            value=arr,
            raw=None,
            conventions=(),
            level=Level.EXTERNAL,
            core="wq-brain",
        )
