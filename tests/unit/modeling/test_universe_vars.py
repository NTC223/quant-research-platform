import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from pipelines.modeling import universe_vars
from pipelines.modeling.universe_vars import build_vars

ROOT = Path(__file__).resolve().parents[3]
UNIVERSE = yaml.safe_load((ROOT / "configs/universes/universe.yaml").read_text(encoding="utf-8"))
SOURCES = yaml.safe_load((ROOT / "configs/sources/data_sources.yaml").read_text(encoding="utf-8"))


@pytest.fixture
def real_universe() -> dict:
    return yaml.safe_load((ROOT / "configs/universes/universe.yaml").read_text(encoding="utf-8"))


def _membership(**over):
    base = {
        "min_price": 1.0,
        "min_market_cap_usd": 5e7,
        "baskets": {
            "TOP3000": {"column": "in_top3000", "top_n": 3000, "exit_rank": 3300, "window_days": 63, "rebalance": "daily"},
            "TOP200": {"column": "in_top200", "top_n": 200, "exit_rank": 220, "window_days": 20, "rebalance": "quarterly"},
        },
        "sp500": {
            "column": "in_topsp500",
            "apply_floors": False,
            "candidates_only": True,
            "drop_assumed_before_first_snapshot": True,
        },
    }
    base.update(over)
    return base


def test_real_config_becomes_the_dbt_var() -> None:
    universe = yaml.safe_load((ROOT / "configs/universes/universe.yaml").read_text(encoding="utf-8"))
    assert build_vars(universe) == {
        "universe": {
            "source_table": "SEP",
            "category": [
                "Domestic Common Stock",
                "Domestic Common Stock Primary Class",
                "Domestic Common Stock Secondary Class",
                "ADR Common Stock",
                "ADR Common Stock Primary Class",
                "ADR Common Stock Secondary Class",
            ],
            "excluded_siccodes": [6770],
            "window_years": 10,
        },
        "universe_baskets": [
            {"column": "in_top3000", "top_n": 3000, "exit_rank": 3300, "window_days": 63, "rebalance": "daily"},
            {"column": "in_top2000", "top_n": 2000, "exit_rank": 2200, "window_days": 20, "rebalance": "quarterly"},
            {"column": "in_top1000", "top_n": 1000, "exit_rank": 1100, "window_days": 63, "rebalance": "quarterly"},
            {"column": "in_top500", "top_n": 500, "exit_rank": 525, "window_days": 126, "rebalance": "daily"},
            {"column": "in_top200", "top_n": 200, "exit_rank": 210, "window_days": 63, "rebalance": "daily"},
        ],
        "universe_sp500": {
            "column": "in_topsp500",
            "apply_floors": False,
            "candidates_only": True,
            "drop_assumed_before_first_snapshot": True,
        },
        "universe_top_n": 3000,
        "universe_exit_rank": 3300,
        "universe_adv_window_days": 63,
        "universe_min_price": 1.0,
        "universe_min_market_cap": 50000000.0,
        "benchmark": "SPY",
    }


def test_benchmark_var_emitted_from_config(real_universe):
    out = build_vars(real_universe)
    assert out.get("benchmark") == "SPY"


def test_baskets_become_ordered_list_with_top3000_first(real_universe):
    universe = {**real_universe, "membership": _membership()}
    out = build_vars(universe)
    assert [b["column"] for b in out["universe_baskets"]] == ["in_top3000", "in_top200"]
    assert out["universe_baskets"][1] == {
        "column": "in_top200",
        "top_n": 200,
        "exit_rank": 220,
        "window_days": 20,
        "rebalance": "quarterly",
    }
    assert (out["universe_top_n"], out["universe_exit_rank"], out["universe_adv_window_days"]) == (3000, 3300, 63)
    assert out["universe_sp500"]["column"] == "in_topsp500"


@pytest.mark.parametrize("bad", [
    {"rebalance": "weekly"},
    {"exit_rank": 100},
    {"window_days": 0},
    {"column": "top200"},
])
def test_bad_basket_is_rejected(real_universe, bad):
    m = _membership()
    m["baskets"]["TOP200"] = {**m["baskets"]["TOP200"], **bad}
    with pytest.raises(ValueError):
        build_vars({**real_universe, "membership": m})


def test_top3000_basket_is_required(real_universe):
    m = _membership()
    del m["baskets"]["TOP3000"]
    with pytest.raises(ValueError, match="TOP3000"):
        build_vars({**real_universe, "membership": m})


@pytest.mark.parametrize(
    "bad_sp500",
    [
        "not_a_dict",
        None,
        {"column": "in_topsp500", "apply_floors": False, "candidates_only": True},
        {**_membership()["sp500"], "extra": True},
        {**_membership()["sp500"], "column": "sp500"},
        {**_membership()["sp500"], "apply_floors": "false"},
        {**_membership()["sp500"], "candidates_only": "false"},
        {**_membership()["sp500"], "drop_assumed_before_first_snapshot": "false"},
    ],
)
def test_bad_sp500_is_rejected(real_universe, bad_sp500):
    m = _membership()
    m["sp500"] = bad_sp500
    with pytest.raises(ValueError):
        build_vars({**real_universe, "membership": m})


_RULE = {"where": {"source_table": "SEP", "category": ["X"]}}


def test_membership_block_is_required() -> None:
    with pytest.raises(ValueError, match="membership"):
        build_vars({"rule": _RULE, "window_years": 3})


@pytest.mark.parametrize(
    "membership",
    [
        {"min_price": -1, "min_market_cap_usd": 5e7, "baskets": {}, "sp500": {}},
        {"min_price": 1.0, "min_market_cap_usd": -1, "baskets": {}, "sp500": {}},
        {"min_price": 1.0},
        {**_membership(), "exchange": "NYSE"},
    ],
)
def test_bad_membership_is_rejected(membership) -> None:
    with pytest.raises(ValueError, match="membership"):
        build_vars({"rule": _RULE, "window_years": 3, "membership": membership})


def test_exit_rank_equal_to_top_n_means_no_buffer() -> None:
    m = _membership(
        min_price=0,
        min_market_cap_usd=0,
        baskets={"TOP3000": {"column": "in_top3000", "top_n": 5, "exit_rank": 5, "window_days": 63, "rebalance": "daily"}},
    )
    out = build_vars({"rule": _RULE, "window_years": 3, "membership": m})
    assert (out["universe_top_n"], out["universe_exit_rank"]) == (5, 5)
    assert (out["universe_min_price"], out["universe_min_market_cap"]) == (0.0, 0.0)


def test_missing_where_not_means_no_exclusion() -> None:
    universe = {
        "rule": {"where": {"source_table": "SEP", "category": ["X"]}},
        "window_years": 3,
        "membership": _membership(),
    }
    assert build_vars(universe)["universe"]["excluded_siccodes"] == []


@pytest.mark.parametrize(
    "broken",
    [
        {"window_years": 10, "membership": _membership()},
        {"rule": {"where": {"source_table": "SEP"}}, "window_years": 10, "membership": _membership()},
        {"rule": {"where": {"source_table": "SEP", "category": []}}, "window_years": 10, "membership": _membership()},
        {"rule": {"where": {"source_table": "SEP", "category": ["X"]}}, "membership": _membership()},
        {"rule": {"where": {"source_table": "SEP", "category": ["X"], "exchange": ["NYSE"]}}, "window_years": 10, "membership": _membership()},
        {"rule": {"where": {"source_table": "SEP", "category": ["X"]}, "where_not": {"sector": ["Y"]}}, "window_years": 10, "membership": _membership()},
    ],
)
def test_a_rule_the_macro_cannot_express_is_rejected(broken: dict) -> None:
    with pytest.raises(ValueError):
        build_vars(broken)


def test_cli_prints_one_line_of_json() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "pipelines.modeling.universe_vars"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    )
    assert result.stdout.count("\n") == 1
    expected = build_vars(UNIVERSE)
    expected["settle_window_days"] = universe_vars.build_window_vars(SOURCES)
    expected["publication"] = universe_vars.build_publication_vars(SOURCES)
    assert json.loads(result.stdout) == expected


def test_settle_windows_come_from_data_sources_yaml():
    sources = yaml.safe_load((ROOT / "configs/sources/data_sources.yaml").read_text(encoding="utf-8"))
    windows = universe_vars.build_window_vars(sources)
    assert windows["sharadar"]["stocks"] == 10
    assert windows["sharadar"]["fundamentals"] == 30
    assert windows["sharadar"]["holdings_ticker"] == 75
    assert "tickers" not in windows["sharadar"]
    assert windows["alpaca"]["daily_bars"] == 10
    assert windows["fred"]["series_observations"] == 30


def test_window_vars_reject_non_positive_window():
    bad = {"sources": {"x": {"endpoints": {"e": {"modes": {"incremental": {"window": {"settle_window_days": 0}}}}}}}}
    try:
        universe_vars.build_window_vars(bad)
    except ValueError as error:
        assert "settle_window_days" in str(error)
    else:
        raise AssertionError("W = 0 phải bị từ chối")


def test_extra_vars_accepts_recompute_from_and_rewrite_floors():
    out = universe_vars.parse_extra_vars('{"recompute_from": "2026-09-01", "rewrite_floors": {"sharadar": {"stocks": "2026-10-01"}}}')
    assert out == {"recompute_from": "2026-09-01", "rewrite_floors": {"sharadar": {"stocks": "2026-10-01"}}}


def test_extra_vars_empty_object_is_allowed():
    assert universe_vars.parse_extra_vars("{}") == {}


@pytest.mark.parametrize("payload", [
    '{"recompute_from": "2026-09-15"}',
    '{"rewrite_floors": {"sharadar": {"stocks": "2026-10-02"}}}',
    '{"universe": {}}',
])
def test_extra_vars_rejects_bad_payload(payload):
    with pytest.raises(ValueError):
        universe_vars.parse_extra_vars(payload)


def test_publication_vars_emitted() -> None:
    sources = yaml.safe_load((ROOT / "configs/sources/data_sources.yaml").read_text(encoding="utf-8"))
    pubs = universe_vars.build_publication_vars(sources)
    assert pubs["sharadar.insiders"] == {"day_offset": 1, "time_et": "02:00"}
    assert pubs["alpaca.daily_bars"] == {"day_offset": 1, "time_et": "00:15"}
    assert pubs["sharadar.stocks"] == {"day_offset": 0, "time_et": "17:30"}
    assert pubs["sharadar.fundamentals"] == {"day_offset": 0, "time_et": "17:30"}
    assert pubs["sharadar.tickers"] == {"day_offset": 0, "time_et": "17:30"}
    assert pubs["sharadar.actions"] == {"day_offset": 0, "time_et": "17:30"}
    assert pubs["sharadar.daily"] == {"day_offset": 0, "time_et": "19:00"}
    assert pubs["sharadar.events"] == {"day_offset": 0, "time_et": "19:00"}
    assert pubs["sharadar.sp500"] == {"day_offset": 0, "time_et": "19:00"}
    assert pubs["sharadar.holdings_ticker"] == {"day_offset": 1, "time_et": "04:00"}
    assert "fred.series_observations" not in pubs

    result = subprocess.run(
        [sys.executable, "-m", "pipelines.modeling.universe_vars"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    )
    payload = json.loads(result.stdout)
    assert payload["publication"]["sharadar.insiders"] == {"day_offset": 1, "time_et": "02:00"}
    assert payload["publication"]["alpaca.daily_bars"] == {"day_offset": 1, "time_et": "00:15"}


def test_missing_publication_rejected() -> None:
    bad_sharadar = {
        "sources": {
            "sharadar": {
                "endpoints": {
                    "stocks": {"enabled": True, "path": "/data/stocks"},
                }
            }
        }
    }
    with pytest.raises(ValueError, match="stocks"):
        universe_vars.build_publication_vars(bad_sharadar)

    bad_alpaca = {
        "sources": {
            "alpaca": {
                "endpoints": {
                    "daily_bars": {"enabled": True, "path": "/stocks/bars"},
                }
            }
        }
    }
    with pytest.raises(ValueError, match="daily_bars"):
        universe_vars.build_publication_vars(bad_alpaca)


@pytest.mark.parametrize("bad_time", ["9:00", "24:00", "12:60", "25:00", "-01:00", "bad"])
def test_bad_time_rejected(bad_time: str) -> None:
    bad = {
        "sources": {
            "sharadar": {
                "endpoints": {
                    "stocks": {
                        "enabled": True,
                        "publication": {"day_offset": 0, "time_et": bad_time},
                    }
                }
            }
        }
    }
    with pytest.raises(ValueError, match="time_et"):
        universe_vars.build_publication_vars(bad)


@pytest.mark.parametrize("bad_offset", [-1, 2, "0", True, None])
def test_bad_day_offset_rejected(bad_offset) -> None:
    bad = {
        "sources": {
            "sharadar": {
                "endpoints": {
                    "stocks": {
                        "enabled": True,
                        "publication": {"day_offset": bad_offset, "time_et": "17:30"},
                    }
                }
            }
        }
    }
    with pytest.raises(ValueError, match="day_offset"):
        universe_vars.build_publication_vars(bad)


