from __future__ import annotations

import csv
import itertools
import re
from pathlib import Path
import pytest

from alpha_dsl.yaml_catalog import load_catalog_dir

ROOT = Path(__file__).resolve().parents[3]
CURATED = ROOT / "analytics" / "dbt" / "models" / "curated"
ALPHA_DIR = CURATED / "alpha_fields"
FIELDS_DIR = ROOT / "configs" / "fields"
SEED_MACRO = ROOT / "analytics" / "dbt" / "seeds" / "seed_macro_series.csv"

COMMON_COLUMNS = {"date", "security_id", "loaded_at"}
FAMILY_MARTS = {
    "curated_fields_price_daily": "__fam_price",
    "curated_fields_vwap_daily": "__fam_vwap",
    "curated_fields_fundamental_daily": "__fam_fundamental",
    "curated_fields_group_daily": "__fam_group",
    "curated_fields_ratios_daily": "__fam_ratios",
    "curated_fields_rolling_daily": "__fam_rolling",
}
VALID_MARTS = set(FAMILY_MARTS) | {"curated_macro_daily"}


def _extract_columns(sql: str) -> set[str]:
    clean = re.sub(r"\{#.*?#\}", "", sql, flags=re.S)
    lines = [line.split("--")[0].strip() for line in clean.splitlines()]
    cols = set()
    in_select = False
    for line in lines:
        if re.match(r"^select\b", line, re.I):
            in_select = True
            continue
        if re.match(r"^from\b", line, re.I) and in_select:
            break
        if not in_select:
            continue
        m_as = re.search(r"\bas\s+([a-z_0-9]+),?$", line, re.I)
        if m_as:
            cols.add(m_as.group(1).lower())
            continue
        m_col = re.search(r"(?:[a-z_0-9]+\.)?([a-z_0-9]+),?$", line, re.I)
        if m_col:
            cols.add(m_col.group(1).lower())
    return cols


def _macro_columns() -> set[str]:
    with SEED_MACRO.open(encoding="utf-8", newline="") as handle:
        return {row["field_name"] for row in csv.DictReader(handle)} | {"date", "loaded_at"}


def test_family_marts_partition_columns():
    mart_columns: dict[str, set[str]] = {}
    for mart_name in FAMILY_MARTS:
        mart_path = ALPHA_DIR / f"{mart_name}.sql"
        assert mart_path.exists(), f"Model file missing: {mart_path}"
        mart_columns[mart_name] = _extract_columns(mart_path.read_text(encoding="utf-8"))

    for m1, m2 in itertools.combinations(FAMILY_MARTS.keys(), 2):
        intersection = mart_columns[m1] & mart_columns[m2]
        assert intersection == COMMON_COLUMNS, (
            f"Intersection of {m1} and {m2} expected {COMMON_COLUMNS}, got {intersection}"
        )

    union_cols = set.union(*mart_columns.values()) - COMMON_COLUMNS
    assert len(union_cols) == 179


def test_each_mart_refs_only_its_family():
    for mart_name, expected_family in FAMILY_MARTS.items():
        mart_path = ALPHA_DIR / f"{mart_name}.sql"
        assert mart_path.exists(), f"Model file missing: {mart_path}"
        sql = mart_path.read_text(encoding="utf-8")
        clean = re.sub(r"\{#.*?#\}", "", sql, flags=re.S)
        clean = "\n".join(line.split("--")[0] for line in clean.splitlines())
        refs = set(re.findall(r"\bref\(\s*'([^']+)'\s*\)", clean))
        expected_refs = {"__spine_daily", expected_family}
        assert refs == expected_refs, f"{mart_name} refs: {refs} != expected {expected_refs}"


def test_catalog_mart_key():
    catalog = load_catalog_dir(FIELDS_DIR)
    gaps: set[str] = set()

    mart_columns: dict[str, set[str]] = {}
    for mart_name in FAMILY_MARTS:
        mart_path = ALPHA_DIR / f"{mart_name}.sql"
        if mart_path.exists():
            mart_columns[mart_name] = _extract_columns(mart_path.read_text(encoding="utf-8"))
        else:
            mart_columns[mart_name] = set()
    mart_columns["curated_macro_daily"] = _macro_columns()

    for name, spec in catalog.specs().items():
        assert spec.mart in VALID_MARTS, f"Field '{name}': mart '{spec.mart}' not in valid marts"
        if spec.name not in gaps:
            col = spec.name if spec.expression else spec.mart_column
            assert col in mart_columns[spec.mart], (
                f"Field '{spec.name}' column '{col}' missing from mart '{spec.mart}'"
            )
