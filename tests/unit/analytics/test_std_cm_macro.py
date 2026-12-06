import csv
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
COMMON = DBT / "models" / "standardize" / "common"
SERIES = (COMMON / "std_cm_macro_series.sql").read_text(encoding="utf-8")
OBSERVATION = (COMMON / "std_cm_macro_observation.sql").read_text(encoding="utf-8")
TREASURY = (DBT / "macros" / "treasury_rate_rows.sql").read_text(encoding="utf-8")
SCHEMA = yaml.safe_load((COMMON / "schema.yml").read_text(encoding="utf-8"))
SEED_PATH = DBT / "seeds" / "seed_macro_series.csv"
CATALOG = yaml.safe_load((ROOT / "configs" / "fields" / "macro.yaml").read_text(encoding="utf-8"))
SOURCES = yaml.safe_load((ROOT / "configs" / "sources" / "data_sources.yaml").read_text(encoding="utf-8"))

REVISABLE = {
    "CPIAUCSL", "CPILFESL", "PCEPI", "PCEPILFE", "PPIACO", "GDP", "A191RL1Q225SBEA",
    "UNRATE", "PAYEMS", "ICSA", "RSAFS", "DTWEXBGS",
}
TENORS = {
    "DGS1MO": "month_1", "DGS3MO": "month_3", "DGS2": "year_2",
    "DGS5": "year_5", "DGS10": "year_10", "DGS30": "year_30",
}


def _seed() -> list[dict]:
    with SEED_PATH.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _model(name: str) -> dict:
    return next(m for m in SCHEMA["models"] if m["name"] == name)


def _key(name: str) -> list[str]:
    return _model(name)["data_tests"][0]["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]


def test_seed_lists_exactly_the_landed_series() -> None:
    assert {row["series_id"] for row in _seed()} == set(SOURCES["runtime_sets"]["fred_macro_series"])
    assert len(_seed()) == 24


def test_seed_field_names_exist_in_the_catalog() -> None:
    catalog_names = {field["name"] for field in CATALOG["fields"]}
    names = [row["field_name"] for row in _seed()]
    assert len(names) == len(set(names))
    assert set(names) <= catalog_names


def test_seed_revisable_flag_and_lag() -> None:
    for row in _seed():
        assert row["revisable"] in {"true", "false"}, row["series_id"]
        assert (row["revisable"] == "true") == (row["series_id"] in REVISABLE), row["series_id"]
        assert bool(row["publication_lag_days"]) == (row["revisable"] == "true"), row["series_id"]


def test_seed_backfill_dates_are_the_measured_ones() -> None:
    declared = {row["series_id"]: row["first_vintage_date"] for row in _seed() if row["first_vintage_date"]}
    assert declared == {"A191RL1Q225SBEA": "2014-09-26", "DTWEXBGS": "2019-02-04"}


def test_seed_tenors() -> None:
    assert {row["series_id"]: row["tenor"] for row in _seed() if row["tenor"]} == TENORS


def test_series_model_is_the_seed() -> None:
    assert "ref('seed_macro_series')" in SERIES
    assert "revisable as is_revisable" in SERIES
    assert "source(" not in SERIES


def test_observation_reads_fred_and_nothing_from_legacy_source() -> None:
    assert "source('raw', 'raw_fred_series_observations')" in OBSERVATION


def test_observation_does_not_go_through_the_version_chain() -> None:
    assert "bitemporal_version_chain(" not in OBSERVATION
    assert "lag(attr_hash)" not in OBSERVATION


def test_missing_values_are_dropped_before_anything_else() -> None:
    assert "value <> '.'" in OBSERVATION
    assert "cast(value as double) is not null" in OBSERVATION


def test_window_boundary_duplicates_are_removed_by_value() -> None:
    assert "lag(observation_value) over (" in OBSERVATION
    assert OBSERVATION.count("partition by series_id, observation_date order by realtime_start, run_date") == 2
    assert "previous_value is null or previous_value <> observation_value" in OBSERVATION


def test_non_revisable_series_keep_only_the_first_published_value() -> None:
    assert "where s.is_revisable or v.version_number = 1" in OBSERVATION
    assert "when not vs.is_revisable then" in OBSERVATION
    assert "vs.publication_day_offset = 0" in OBSERVATION


def test_backfilled_history_uses_the_assumed_lag_never_later_than_the_real_date() -> None:
    assert "vs.observation_date < vs.first_vintage_date" in OBSERVATION
    assert "kf_assumed < kf_primary" in OBSERVATION
    assert OBSERVATION.count("'assumed_filing_lag'") == 2
    assert "'business_date'" in OBSERVATION
    assert "system_time" not in OBSERVATION


def test_known_from_uses_session_calendar_and_l2() -> None:
    assert "{{ prev_session() }}" in OBSERVATION
    assert "l2_known_from(" in OBSERVATION
    assert "std_cm_next_trading_day" not in OBSERVATION


def test_rows_not_yet_knowable_are_held_back() -> None:
    assert "source('raw', 'raw_load_log')" in OBSERVATION
    assert "c.known_from <= r.max_known_from" in OBSERVATION


def test_no_anonymous_subquery() -> None:
    for text in (SERIES, OBSERVATION, TREASURY):
        assert "from (" not in text
        assert "join (" not in text
        assert "qualify" not in text.lower()


def test_treasury_rate_is_a_filter_of_the_observation_table() -> None:
    assert "ref('std_cm_macro_observation')" in TREASURY
    assert "ref('std_cm_macro_series')" in TREASURY
    assert "where tenor is not null" in TREASURY
    assert "source(" not in TREASURY
    assert "lateral view stack(" not in TREASURY


def test_schema_keys() -> None:
    assert _key("std_cm_macro_observation") == ["series_id", "observation_date", "known_from"]


def test_schema_declares_fk_from_observation_to_series() -> None:
    column = next(c for c in _model("std_cm_macro_observation")["columns"] if c["name"] == "series_id")
    relationships = [t["relationships"] for t in column["data_tests"] if isinstance(t, dict) and "relationships" in t]
    assert relationships == [{"to": "ref('std_cm_macro_series')", "field": "series_id"}]


def test_macro_exposes_tenor() -> None:
    assert "s.tenor" in TREASURY
    assert "where tenor is not null" in TREASURY


def test_values_repeated_after_rounding_collisions_are_collapsed() -> None:
    assert "lag(observation_value) over (partition by series_id, observation_date order by known_from) as previous_kept_value" in OBSERVATION
    assert "c.previous_kept_value is null or c.previous_kept_value <> c.observation_value" in OBSERVATION
    assert "from collapsed c" in OBSERVATION
