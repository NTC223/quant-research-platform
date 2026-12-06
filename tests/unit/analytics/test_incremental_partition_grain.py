import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MODELS = ROOT / "analytics/dbt/models"
EXPECTED = {"std_tx_daily_price_bar", "std_tx_alpaca_daily_bar", "std_ac_valuation_metric"}


def _incremental_models():
    for path in MODELS.rglob("*.sql"):
        text = path.read_text(encoding="utf-8")
        if re.search(r"materialized\s*=\s*'incremental'", text):
            yield path.stem, text


def test_expected_standardize_models_are_incremental():
    names = {name for name, _ in _incremental_models() if name.startswith("std_")}
    assert EXPECTED <= names


def test_insert_overwrite_models_partition_by_month():
    for name, text in _incremental_models():
        if "insert_overwrite" not in text:
            continue
        partition = re.search(r"partition_by\s*=\s*\[([^\]]*)\]", text)
        assert partition, name
        assert re.fullmatch(r"\s*'months\([a-z_]+\)'\s*", partition.group(1)), (name, partition.group(1))


SIMPLE_MACRO = (ROOT / "analytics/dbt/macros/std_simple_model.sql").read_text(encoding="utf-8")


def test_incremental_branch_filters_by_origin_date_with_rewrite_floor():
    for name, text in _incremental_models():
        if name not in EXPECTED:
            continue
        if "std_simple_model(" in text:
            assert re.search(r"rewrite\s*=\s*\('sharadar',\s*'daily'\)", text), name
        else:
            assert "is_incremental()" in text, name
            assert "rewrite_floor(" in text, name
            assert "origin_date" in text, name
    assert "is_incremental()" in SIMPLE_MACRO and "rewrite_floor(" in SIMPLE_MACRO and "origin_date" in SIMPLE_MACRO
