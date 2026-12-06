import pytest
from pydantic import ValidationError

from app.schemas.alpha import SimulationCreate, SimulationSettings


def _base_payload(**settings_override) -> dict:
    return {
        "alpha_id": 1,
        "start_date": "2020-01-01",
        "end_date": "2020-12-31",
        "settings": settings_override,
    }


def test_invalid_neutralization_raises_validation_error():
    with pytest.raises(ValidationError):
        SimulationCreate.model_validate(_base_payload(neutralization="subindustry"))


def test_invalid_pasteurize_raises_validation_error():
    with pytest.raises(ValidationError):
        SimulationCreate.model_validate(_base_payload(pasteurize="maybe"))


def test_invalid_nan_handling_raises_validation_error():
    with pytest.raises(ValidationError):
        SimulationCreate.model_validate(_base_payload(nan_handling="x"))


def test_invalid_universe_raises_validation_error():
    with pytest.raises(ValidationError):
        SimulationCreate.model_validate(_base_payload(universe="NOPE"))


def test_valid_and_default_settings_pass():
    sim_default = SimulationCreate.model_validate(
        {"alpha_id": 1, "start_date": "2020-01-01", "end_date": "2020-12-31"}
    )
    assert sim_default.settings.neutralization == "market"
    assert sim_default.settings.pasteurize == "on"
    assert sim_default.settings.nan_handling == "off"
    assert sim_default.settings.universe == "TOP3000"
    assert sim_default.universe == "TOP3000"

    for neut in ["none", "market", "sector", "industry"]:
        sim = SimulationCreate.model_validate(_base_payload(neutralization=neut))
        assert sim.settings.neutralization == neut

    for past in ["on", "off"]:
        sim = SimulationCreate.model_validate(_base_payload(pasteurize=past))
        assert sim.settings.pasteurize == past

    for nan_h in ["on", "off"]:
        sim = SimulationCreate.model_validate(_base_payload(nan_handling=nan_h))
        assert sim.settings.nan_handling == nan_h

    for univ in ["TOP3000", "TOP200", "TOPSP500"]:
        sim = SimulationCreate.model_validate(_base_payload(universe=univ))
        assert sim.settings.universe == univ
        assert sim.universe == univ


def test_top_level_universe_ignored_as_before():
    sim = SimulationCreate.model_validate(
        {
            "alpha_id": 1,
            "start_date": "2020-01-01",
            "end_date": "2020-12-31",
            "universe": "NOPE",
            "settings": {"universe": "TOP200"},
        }
    )
    assert sim.universe == "TOP200"

    sim_def = SimulationCreate.model_validate(
        {
            "alpha_id": 1,
            "start_date": "2020-01-01",
            "end_date": "2020-12-31",
            "universe": "NOPE",
        }
    )
    assert sim_def.universe == "TOP3000"
