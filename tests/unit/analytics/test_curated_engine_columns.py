from __future__ import annotations

from pathlib import Path
import re
import pytest

from pipelines.modeling.column_op import extract_select_columns

REPO_ROOT = Path(__file__).resolve().parents[3]
COMPILED_DIR = REPO_ROOT / "analytics" / "dbt" / "target" / "compiled" / "alpha_lakehouse_dbt" / "models" / "curated"

DROPPED_COLUMNS = {
    "curated_fields_price_daily": ["symbol"],
    "curated_fields_vwap_daily": ["symbol"],
    "curated_fields_fundamental_daily": ["symbol"],
    "curated_fields_group_daily": ["symbol"],
    "curated_fields_ratios_daily": ["symbol"],
    "curated_fields_rolling_daily": ["symbol"],
    "curated_universe_membership": ["symbol", "adv_sessions"],
    "__fam_price": ["open", "high", "low", "volume", "typical_price", "adv20"],
    "__fam_vwap": ["vwap", "vwap_is_proxy"],
    "__fam_ttm": ["period_end_date", "__n_flow", "__n_all", "__collapse_rn"],
    "__fam_ttm_periodic": ["__n_flow", "__n_all"],
    "__fam_earnings": ["period_end_date", "__collapse_rn"],
    "__fam_benchmark": ["total_return_ratio"],
}

PLAN_B_EXEMPTIONS = {
    "__fam_ratios": {"net_income_common_ttm", "operating_income_ttm"},
    "curated_fields_ratios_daily": {"net_income_common_ttm", "operating_income_ttm"},
}


def find_compiled_file(model_name: str) -> Path | None:
    if not COMPILED_DIR.exists():
        return None
    matches = list(COMPILED_DIR.rglob(f"{model_name}.sql"))
    matches = [m for m in matches if "schema.yml" not in m.parts]
    return matches[0] if matches else None


@pytest.mark.parametrize("model_name,dropped_cols", list(DROPPED_COLUMNS.items()))
def test_compiled_sql_does_not_contain_dropped_columns(model_name: str, dropped_cols: list[str]):
    if not COMPILED_DIR.exists():
        pytest.skip("chạy dbt compile trước")

    compiled_path = find_compiled_file(model_name)
    assert compiled_path is not None, f"Không tìm thấy file compile cho model {model_name}"

    compiled_sql = compiled_path.read_text(encoding="utf-8")
    actual_cols = extract_select_columns(compiled_sql)

    remaining_dropped = [col for col in dropped_cols if col in actual_cols]
    assert not remaining_dropped, f"Model {model_name} vẫn chọn cột bị bỏ: {remaining_dropped}"

