from app.schemas.alpha import SimulationCreate


def test_run_universe_follows_settings_universe():
    sim = SimulationCreate(
        alpha_id=1,
        start_date="2019-01-01",
        end_date="2023-12-31",
        settings={"universe": "TOP200"},
    )
    assert sim.universe == "TOP200"


def test_default_run_universe_is_top3000():
    sim = SimulationCreate(
        alpha_id=1,
        start_date="2019-01-01",
        end_date="2023-12-31",
    )
    assert sim.universe == "TOP3000"


def test_client_sent_universe_overwritten_by_settings():
    sim = SimulationCreate(
        alpha_id=1,
        start_date="2019-01-01",
        end_date="2023-12-31",
        universe="SP500",
        settings={"universe": "TOP200"},
    )
    assert sim.universe == "TOP200"
