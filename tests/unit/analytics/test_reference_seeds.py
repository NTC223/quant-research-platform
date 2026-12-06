import csv
from pathlib import Path
import re

import yaml

ROOT = Path(__file__).resolve().parents[3]
SEEDS = ROOT / "analytics" / "dbt" / "seeds"

EXPECTED = {
    "seed_iso_4217_currency.csv": ["currency_code", "currency_name", "minor_unit"],
    "seed_iso_3166_country.csv": ["country_code", "country_name", "region"],
    "seed_sic_code.csv": ["sic_code", "sic_description", "sic_group"],
    "seed_sec_transaction_code.csv": ["transaction_code", "description", "category"],
    "seed_macro_series.csv": [
        "series_id", "field_name", "frequency", "unit", "tenor",
        "revisable", "publication_lag_days", "first_vintage_date",
        "publication_calendar", "publication_day_offset", "publication_time_et", "stale_after_days",
    ],
    "seed_sec_8k_item.csv": ["event_code", "item_number", "item_name"],
    "seed_market_calendar.csv": ["calendar", "closed_date"],
}


def _composite_key_cols(seed: dict) -> list[str] | None:
    for t in seed.get("data_tests") or []:
        if isinstance(t, dict) and "dbt_utils.unique_combination_of_columns" in t:
            return t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
    return None


def test_seed_files_exist_with_expected_header() -> None:
    for name, header in EXPECTED.items():
        path = SEEDS / name
        assert path.exists(), f"missing seed {name}"
        with path.open(encoding="utf-8", newline="") as fh:
            assert next(csv.reader(fh)) == header


def test_seed_keys_are_unique_and_non_empty() -> None:
    doc = yaml.safe_load((SEEDS / "schema.yml").read_text(encoding="utf-8"))
    seed_map = {s["name"]: s for s in doc["seeds"]}
    for name, header in EXPECTED.items():
        seed = seed_map[name.replace(".csv", "")]
        composite = _composite_key_cols(seed)
        key_cols = composite if composite else [header[0]]
        with (SEEDS / name).open(encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        keys = [tuple(r[c] for c in key_cols) for r in rows]
        assert all(all(k.strip() for k in key) for key in keys), f"{name} có khoá rỗng"
        assert len(keys) == len(set(keys)), f"{name} có khoá trùng"
        assert len(rows) > 0


def test_seeds_declared_with_tests() -> None:
    doc = yaml.safe_load((SEEDS / "schema.yml").read_text(encoding="utf-8"))
    names = {s["name"] for s in doc["seeds"]}
    assert names == {p.replace(".csv", "") for p in EXPECTED}
    for seed in doc["seeds"]:
        composite = _composite_key_cols(seed)
        if composite:
            col_map = {c["name"]: c for c in seed["columns"]}
            for col_name in composite:
                assert col_name in col_map, f"cột {col_name} trong combination thiếu ở columns"
                tests = col_map[col_name].get("data_tests") or []
                assert any(t == "not_null" for t in tests), f"{col_name} thiếu test not_null"
        else:
            key = seed["columns"][0]
            assert set(key["data_tests"]) == {"not_null", "unique"}


def test_macro_series_publication_columns() -> None:
    path = SEEDS / "seed_macro_series.csv"
    with path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 24
    valid_calendars = {"NYSE", "FED", "SIFMA"}
    time_re = re.compile(r"^\d\d:\d\d$")
    by_id = {r["series_id"]: r for r in rows}

    assert by_id["SOFR"]["publication_calendar"] == "SIFMA"
    assert by_id["SOFR"]["publication_day_offset"] == "1"
    assert by_id["SOFR"]["publication_time_et"] == "08:00"

    assert by_id["VIXCLS"]["publication_calendar"] == "NYSE"
    assert by_id["VIXCLS"]["publication_day_offset"] == "1"
    assert by_id["VIXCLS"]["publication_time_et"] == "09:37"

    assert by_id["SP500"]["publication_calendar"] == "NYSE"
    assert by_id["SP500"]["publication_day_offset"] == "0"
    assert by_id["SP500"]["publication_time_et"] == "20:03"

    for r in rows:
        assert r["publication_calendar"] in valid_calendars, f"{r['series_id']} invalid calendar"
        assert time_re.match(r["publication_time_et"]), f"{r['series_id']} invalid time format"
        hh, mm = map(int, r["publication_time_et"].split(":"))
        assert 0 <= hh < 24 and 0 <= mm < 60, f"{r['series_id']} invalid time range"
        if r["revisable"].lower() == "true":
            assert r["publication_day_offset"] == "", (
                f"{r['series_id']} revisable should have empty publication_day_offset"
            )
        else:
            assert r["publication_day_offset"] in {"0", "1"}, (
                f"{r['series_id']} non-revisable publication_day_offset must be 0 or 1"
            )
