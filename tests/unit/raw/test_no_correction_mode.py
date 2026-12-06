from datetime import date
from pathlib import Path

import pytest

from pipelines.landing.run_batch import parse_args
from pipelines.raw.scd2.rules import (
    AppliedRun,
    LandingModeError,
    previous_run,
    validate_landing_mode,
)

ROOT = Path(__file__).resolve().parents[3]


def test_validate_landing_mode_rejects_correction():
    with pytest.raises(LandingModeError):
        validate_landing_mode("correction")
    with pytest.raises(LandingModeError):
        validate_landing_mode("incremental+correction")
    with pytest.raises(LandingModeError):
        validate_landing_mode("backfill+correction")
    with pytest.raises(LandingModeError):
        validate_landing_mode("invalid_mode")
    validate_landing_mode("backfill")
    validate_landing_mode("incremental")
    validate_landing_mode("backfill+incremental")


def test_cli_rejects_correction(monkeypatch):
    monkeypatch.setattr("sys.argv", ["run_batch", "--mode", "correction"])
    with pytest.raises(SystemExit):
        parse_args()


def test_cli_has_no_date_from(monkeypatch):
    monkeypatch.setattr("sys.argv", ["run_batch", "--date-from", "2026-10-01"])
    with pytest.raises(SystemExit):
        parse_args()
    monkeypatch.setattr("sys.argv", ["run_batch"])
    args = parse_args()
    assert not hasattr(args, "date_from")


def test_previous_run_ignores_nothing_special():
    applied = [
        AppliedRun(date(2026, 10, 20), "backfill"),
        AppliedRun(date(2026, 10, 21), "incremental"),
    ]
    assert previous_run(applied, date(2026, 10, 22)) == date(2026, 10, 21)


def test_raw_sources_have_no_correction_token():
    allowed = {
        "pipelines/landing/fetchers/symbol_bars.py",
        "pipelines/raw/scd2/rules.py",
        "pipelines/raw/scd2/units.py",
    }
    offenders = []
    for base in [ROOT / "pipelines" / "landing", ROOT / "pipelines" / "raw"]:
        for p in sorted(base.rglob("*.py")):
            rel = str(p.relative_to(ROOT))
            if rel not in allowed and "correction" in p.read_text(encoding="utf-8"):
                offenders.append(rel)
    for p in sorted((ROOT / "analytics" / "dbt" / "macros").glob("*.sql")):
        rel = str(p.relative_to(ROOT))
        if rel not in allowed and "correction" in p.read_text(encoding="utf-8"):
            offenders.append(rel)
    assert not offenders, f"Files containing 'correction': {offenders}"

