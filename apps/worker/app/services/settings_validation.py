from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from alpha_dsl.simulation_settings import (
    NAN_HANDLING_VALUES,
    NEUTRALIZATION_VALUES,
    PASTEURIZE_VALUES,
)


class SettingsError(Exception):
    pass


@dataclass(frozen=True)
class ResolvedSettings:
    delay: int = 1
    decay: int = 0
    truncation: float = 0.08
    neutralization: str = "market"
    pasteurize: str = "on"
    nan_handling: str = "off"
    book_size: float = 20_000_000.0
    test_period_years: int = 0
    universe: str = "TOP3000"


def validate_settings(raw: dict[str, Any] | None) -> ResolvedSettings:
    if raw is None:
        raw = {}
    elif not isinstance(raw, dict):
        raise SettingsError(f"Settings must be a dictionary, got {type(raw).__name__}")

    delay = raw.get("delay", 1)
    if not isinstance(delay, int) or isinstance(delay, bool) or delay != 1:
        raise SettingsError(
            f"Invalid delay: {delay!r}. Must be 1 (Sharadar data is EOD daily, intraday delay 0 is not meaningful)."
        )

    decay = raw.get("decay", 0)
    if not isinstance(decay, int) or isinstance(decay, bool) or decay < 0:
        raise SettingsError(f"Invalid decay: {decay!r}. Must be an integer >= 0.")

    truncation = raw.get("truncation", 0.08)
    if not isinstance(truncation, (int, float)) or isinstance(truncation, bool) or not (0.0 <= truncation <= 1.0):
        raise SettingsError(
            f"Invalid truncation: {truncation!r}. Must be a float in [0.0, 1.0] (0 = off)."
        )
    truncation = float(truncation)

    neutralization = raw.get("neutralization", "market")
    if not isinstance(neutralization, str) or neutralization not in NEUTRALIZATION_VALUES:
        raise SettingsError(
            f"Invalid neutralization: {neutralization!r}. Must be one of {{'none', 'market', 'sector', 'industry'}}."
        )

    pasteurize = raw.get("pasteurize", "on")
    if not isinstance(pasteurize, str) or pasteurize not in PASTEURIZE_VALUES:
        raise SettingsError(f"Invalid pasteurize: {pasteurize!r}. Must be 'on' or 'off'.")

    nan_handling = raw.get("nan_handling", "off")
    if not isinstance(nan_handling, str) or nan_handling not in NAN_HANDLING_VALUES:
        raise SettingsError(f"Invalid nan_handling: {nan_handling!r}. Must be 'on' or 'off'.")

    book_size = raw.get("book_size", 20_000_000.0)
    if not isinstance(book_size, (int, float)) or isinstance(book_size, bool) or book_size <= 0:
        raise SettingsError(f"Invalid book_size: {book_size!r}. Must be a number > 0.")
    book_size = float(book_size)

    test_period_years = raw.get("test_period_years", 0)
    if (
        not isinstance(test_period_years, int)
        or isinstance(test_period_years, bool)
        or not (0 <= test_period_years <= 5)
    ):
        raise SettingsError(
            f"Invalid test_period_years: {test_period_years!r}. Must be an integer in [0, 5]."
        )

    from app.services.universe_registry import UnknownUniverseError, get_universe

    universe = (raw or {}).get("universe", "TOP3000")
    try:
        get_universe(universe)
    except UnknownUniverseError as exc:
        raise SettingsError(str(exc)) from exc

    return ResolvedSettings(
        delay=delay,
        decay=decay,
        truncation=truncation,
        neutralization=neutralization,
        pasteurize=pasteurize,
        nan_handling=nan_handling,
        book_size=book_size,
        test_period_years=test_period_years,
        universe=universe,
    )
