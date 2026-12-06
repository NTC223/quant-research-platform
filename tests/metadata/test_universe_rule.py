import csv
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
UNIVERSE = yaml.safe_load((ROOT / "configs" / "universes" / "universe.yaml").read_text(encoding="utf-8"))
TICKERS_CSV = Path.home() / "sharadar-original" / "tickers" / "tickers.csv"
CHOSEN_CSV = Path.home() / "sharadar-original" / "universe_candidates_2016.csv"


def test_rule_has_the_shape_standardize_reads() -> None:
    rule = UNIVERSE["rule"]

    assert rule["source_table"] == "lakehouse.raw.raw_sharadar_tickers"
    assert rule["where"]["source_table"] == "SEP"
    assert "exchange" not in rule["where"]
    assert rule["where_not"] == {"siccode": [6770]}
    assert rule["where"]["category"] == [
        "Domestic Common Stock", "Domestic Common Stock Primary Class", "Domestic Common Stock Secondary Class",
        "ADR Common Stock", "ADR Common Stock Primary Class", "ADR Common Stock Secondary Class",
    ]
    assert UNIVERSE["membership"] == {
        "min_price": 1.0,
        "min_market_cap_usd": 50000000,
        "baskets": {
            "TOP3000": {"column": "in_top3000", "top_n": 3000, "exit_rank": 3300, "window_days": 63, "rebalance": "daily"},
            "TOP2000": {"column": "in_top2000", "top_n": 2000, "exit_rank": 2200, "window_days": 20, "rebalance": "quarterly"},
            "TOP1000": {"column": "in_top1000", "top_n": 1000, "exit_rank": 1100, "window_days": 63, "rebalance": "quarterly"},
            "TOP500": {"column": "in_top500", "top_n": 500, "exit_rank": 525, "window_days": 126, "rebalance": "daily"},
            "TOP200": {"column": "in_top200", "top_n": 200, "exit_rank": 210, "window_days": 63, "rebalance": "daily"},
        },
        "sp500": {
            "column": "in_topsp500",
            "apply_floors": False,
            "candidates_only": True,
            "drop_assumed_before_first_snapshot": True,
        },
    }
    assert rule["last_price_date_not_before"] == "window_start"
    assert UNIVERSE["window_years"] == 10
    assert "symbols" not in UNIVERSE


def test_start_date_is_kept_for_the_dag_factory() -> None:
    assert UNIVERSE["start_date"] == "2026-10-05"


@pytest.mark.skipif(
    not (TICKERS_CSV.is_file() and CHOSEN_CSV.is_file()),
    reason="file đối chiếu Sharadar nằm ngoài repo (~/sharadar-original)",
)
def test_rule_keeps_the_2026_10_07_set_and_adds_only_adr() -> None:
    where = UNIVERSE["rule"]["where"]
    excluded_sic = {str(code) for code in UNIVERSE["rule"]["where_not"]["siccode"]}
    window_start = "2016-01-01"
    with TICKERS_CSV.open(encoding="utf-8", newline="") as file:
        rows = [
            row for row in csv.DictReader(file)
            if row["table"] == where["source_table"]
            and row["category"] in where["category"]
            and row["siccode"] not in excluded_sic
            and row["lastpricedate"] >= window_start
        ]
    selected = {row["permaticker"] for row in rows}
    with CHOSEN_CSV.open(encoding="utf-8", newline="") as file:
        chosen = {row["permaticker"] for row in csv.DictReader(file)}

    assert len(chosen) == 7486
    assert chosen <= selected
    added = [row for row in rows if row["permaticker"] not in chosen]
    assert added and all(row["category"].startswith("ADR Common Stock") for row in added)
