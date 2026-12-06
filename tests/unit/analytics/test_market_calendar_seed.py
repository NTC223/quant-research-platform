from datetime import date
from pathlib import Path
import csv

ROOT = Path(__file__).resolve().parents[3]
SEED_PATH = ROOT / "analytics" / "dbt" / "seeds" / "seed_market_calendar.csv"


def _read_seed_records() -> list[dict[str, str]]:
    assert SEED_PATH.exists(), f"Seed file missing: {SEED_PATH}"
    with SEED_PATH.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        assert reader.fieldnames == ["calendar", "closed_date"], (
            f"Unexpected fieldnames: {reader.fieldnames}"
        )
        return list(reader)


def test_known_closures() -> None:
    records = _read_seed_records()
    closures = {(r["calendar"], r["closed_date"]) for r in records}

    assert ("NYSE", "2001-09-11") in closures
    assert ("NYSE", "2012-10-29") in closures
    assert ("NYSE", "2018-12-05") in closures
    assert ("NYSE", "2025-01-09") in closures
    assert ("NYSE", "2024-03-29") in closures

    assert ("FED", "2024-10-14") in closures
    assert ("FED", "2024-11-11") in closures

    assert ("NYSE", "2024-10-14") not in closures
    assert ("SIFMA", "2024-10-14") in closures


def test_fed_saturday_rule() -> None:
    records = _read_seed_records()
    closures = {(r["calendar"], r["closed_date"]) for r in records}

    assert ("FED", "2021-12-31") not in closures
    assert ("FED", "2021-07-05") in closures


def test_juneteenth_starts() -> None:
    records = _read_seed_records()
    closures = {(r["calendar"], r["closed_date"]) for r in records}

    assert ("NYSE", "2022-06-20") in closures
    assert ("NYSE", "2021-06-18") not in closures

    assert ("FED", "2022-06-20") in closures
    assert ("FED", "2021-06-18") not in closures


def test_coverage() -> None:
    records = _read_seed_records()
    assert len(records) > 0

    calendars = {r["calendar"] for r in records}
    assert calendars == {"NYSE", "FED", "SIFMA"}

    keys = [(r["calendar"], r["closed_date"]) for r in records]
    assert len(keys) == len(set(keys)), "Duplicate (calendar, closed_date) found in seed"

    all_dates = [date.fromisoformat(r["closed_date"]) for r in records]

    for dt in all_dates:
        assert dt.weekday() < 5, f"Weekend date found in seed: {dt}"

    target_max = date(date.today().year + 1, 12, 31)
    for cal in ("NYSE", "FED", "SIFMA"):
        cal_dates = [date.fromisoformat(r["closed_date"]) for r in records if r["calendar"] == cal]
        assert len(cal_dates) > 0, f"No dates for calendar {cal}"
        cal_min = min(cal_dates)
        cal_max = max(cal_dates)
        assert cal_min <= date(1990, 1, 2), f"min_date for {cal} {cal_min} > 1990-01-02"
        assert cal_max >= target_max, f"max_date for {cal} {cal_max} < {target_max}"
