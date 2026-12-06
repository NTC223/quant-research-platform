from app.services.universe_registry import load_registry


def test_b2b_params_present_for_every_universe() -> None:
    reg = load_registry()
    for name, spec in reg.items():
        assert spec.corr_threshold is not None, name
        assert spec.corr_window_years >= 1, name
        assert spec.corr_sharpe_margin >= 1.0, name
        assert not hasattr(spec, "dd_stop"), name
        assert not hasattr(spec, "sharpe_window"), name
        assert not hasattr(spec, "realloc_period"), name
        assert not hasattr(spec, "ema_alpha"), name
        assert not hasattr(spec, "w_max"), name
        assert not hasattr(spec, "w_seed"), name


def test_production_universe_keeps_brain_values() -> None:
    spec = load_registry()["TOP3000"]
    assert spec.corr_threshold == 0.70
    assert spec.corr_window_years == 4
    assert spec.corr_sharpe_margin == 1.1
