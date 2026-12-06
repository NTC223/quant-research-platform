import pytest
from app.services.settings_validation import (
    ResolvedSettings,
    SettingsError,
    validate_settings,
)


@pytest.mark.parametrize(
    "bad",
    [
        {"book_size": 0},
        {"book_size": -100},
        {"truncation": 2},
        {"truncation": -0.1},
        {"neutralization": "foo"},
        {"decay": -1},
        {"decay": 1.5},
        {"delay": 0},
        {"delay": 2},
        {"test_period_years": 6},
        {"test_period_years": -1},
        {"test_period_years": 1.5},
        {"pasteurize": "invalid"},
        {"nan_handling": "invalid"},
    ],
)
def test_invalid_settings_rejected(bad: dict) -> None:
    with pytest.raises(SettingsError):
        validate_settings(bad)


def test_defaults_applied_and_returned() -> None:
    r = validate_settings({})
    assert (r.delay, r.decay, r.truncation) == (1, 0, 0.08)
    assert r.book_size == 20_000_000
    assert (r.neutralization, r.pasteurize, r.nan_handling) == ("market", "on", "off")
    assert r.test_period_years == 0


def test_truncation_zero_means_off_not_null() -> None:
    assert validate_settings({"truncation": 0}).truncation == 0


def test_valid_custom_settings() -> None:
    custom = {
        "delay": 1,
        "decay": 5,
        "truncation": 0.05,
        "neutralization": "sector",
        "pasteurize": "off",
        "nan_handling": "on",
        "book_size": 10_000_000.0,
        "test_period_years": 3,
    }
    r = validate_settings(custom)
    assert r.delay == 1
    assert r.decay == 5
    assert r.truncation == 0.05
    assert r.neutralization == "sector"
    assert r.pasteurize == "off"
    assert r.nan_handling == "on"
    assert r.book_size == 10_000_000.0
    assert r.test_period_years == 3


def test_all_neutralization_options() -> None:
    for mode in ["none", "market", "sector", "industry"]:
        r = validate_settings({"neutralization": mode})
        assert r.neutralization == mode


def test_test_period_years_range() -> None:
    for y in range(6):
        r = validate_settings({"test_period_years": y})
        assert r.test_period_years == y
