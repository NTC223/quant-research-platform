import pytest
from app.services.settings_validation import ResolvedSettings, SettingsError, validate_settings


def test_universe_defaults_to_top3000():
    assert validate_settings({}).universe == "TOP3000"


def test_universe_passes_through_when_it_is_in_the_registry():
    assert validate_settings({"universe": "STUB5"}).universe == "STUB5"


def test_unknown_universe_is_a_settings_error_not_a_registry_error():
    with pytest.raises(SettingsError, match="TOP42"):
        validate_settings({"universe": "TOP42"})


def test_resolved_settings_still_frozen():
    s = validate_settings({})
    with pytest.raises(Exception):
        s.universe = "TOP1000"
