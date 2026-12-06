import pytest
from app.services.universe_registry import (
    UniverseSpec, UnknownUniverseError, get_universe, sub_universe_size,
    sub_universe_mask_column,
)


def test_top3000_has_top1000_as_sub_universe():
    spec = get_universe("TOP3000")
    assert spec == UniverseSpec(
        name="TOP3000", size=3000, mask_column="in_top3000", sub_universe="TOP1000",
        min_instruments=100, min_days_ratio=0.80,
        sharpe_cutoff=1.25, fitness_cutoff=1.0,
        turnover_min=0.01, turnover_max=0.70, max_weight_cutoff=0.10,
        corr_threshold=0.70, corr_window_years=4, corr_sharpe_margin=1.1,
    )


def test_sub_universe_size_resolves_through_the_registry():
    assert sub_universe_size(get_universe("TOP3000")) == 1000


def test_sub_universe_size_is_none_when_there_is_no_next_basket():
    assert sub_universe_size(get_universe("TOP200")) is None


def test_top1000_sub_universe_is_top500_per_r16_17():
    assert sub_universe_size(get_universe("TOP1000")) == 500


def test_stub5_exists_so_b1_is_acceptance_testable_on_five_symbols():
    spec = get_universe("STUB5")
    assert spec.size == 5
    assert spec.min_instruments == 3


def test_unknown_universe_fails_loud():
    with pytest.raises(UnknownUniverseError, match="TOP42"):
        get_universe("TOP42")


def test_every_basket_names_its_mask_column():
    expected = {
        "TOP3000": "in_top3000",
        "TOP2000": "in_top2000",
        "TOP1000": "in_top1000",
        "TOP500": "in_top500",
        "TOP200": "in_top200",
        "TOPSP500": "in_topsp500",
        "STUB5": "in_top3000",
    }
    assert {n: get_universe(n).mask_column for n in expected} == expected


def test_sub_universe_mask_column_follows_registry():
    assert sub_universe_mask_column(get_universe("TOP3000")) == "in_top1000"
    assert sub_universe_mask_column(get_universe("TOP2000")) == "in_top1000"
    assert sub_universe_mask_column(get_universe("TOP500")) == "in_top200"
    assert sub_universe_mask_column(get_universe("TOP1000")) == "in_top500"
    assert sub_universe_mask_column(get_universe("TOP200")) is None
    assert sub_universe_mask_column(get_universe("TOPSP500")) is None
    assert sub_universe_mask_column(get_universe("STUB5")) is None


def test_old_thresholds_removed():
    for name in ["TOP3000", "STUB5"]:
        spec = get_universe(name)
        assert not hasattr(spec, "os_sharpe_floor")
        assert not hasattr(spec, "os_returns_floor")
        assert not hasattr(spec, "os_sharpe_min")
        assert not hasattr(spec, "os_is_sharpe_ratio_min")
        assert not hasattr(spec, "dd_stop")
        assert not hasattr(spec, "sharpe_window")
        assert not hasattr(spec, "realloc_period")
        assert not hasattr(spec, "ema_alpha")
        assert not hasattr(spec, "w_max")
        assert not hasattr(spec, "w_seed")
        assert not hasattr(spec, "rank_w_sharpe")
        assert not hasattr(spec, "rank_w_return")
        assert not hasattr(spec, "rank_w_drawdown")
        assert not hasattr(spec, "rank_w_turnover")

