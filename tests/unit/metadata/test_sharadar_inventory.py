from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT_PATH = ROOT / "scripts" / "dev" / "sharadar_inventory.py"

spec = importlib.util.spec_from_file_location("sharadar_inventory", SCRIPT_PATH)
inventory = importlib.util.module_from_spec(spec)
assert spec.loader is not None
sys.modules[spec.name] = inventory
spec.loader.exec_module(inventory)


def test_classify_keeps_only_sharadar_data() -> None:
    result = inventory.classify(
        landing_keys=[
            "landing/sharadar/stocks/dt=2026-10-05/incremental/page-00000.csv",
            "landing/sharadar/stocks/dt=2026-10-05/incremental/_SUCCESS.json",
            "landing/fred/series_observations/dt=2026-10-05/DFF.json",
            "landing/othersrc/profile/dt=2026-10-01/AAPL.json",
        ],
        table_names=["raw_sharadar_stocks", "raw_fred_series_observations", "raw_othersrc_profile", "raw_sharadar_tickers"],
    )

    assert result == {
        "landing_objects": [
            "landing/sharadar/stocks/dt=2026-10-05/incremental/_SUCCESS.json",
            "landing/sharadar/stocks/dt=2026-10-05/incremental/page-00000.csv",
        ],
        "tables": ["raw_sharadar_stocks", "raw_sharadar_tickers"],
    }


def test_the_script_has_no_delete_capability() -> None:
    source = SCRIPT_PATH.read_text(encoding="utf-8")

    for forbidden in ("delete_object", "delete_objects", "DROP TABLE", "drop_table", ".unlink(", "rmtree"):
        assert forbidden not in source
