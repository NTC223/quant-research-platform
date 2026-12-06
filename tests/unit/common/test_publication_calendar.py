from datetime import date, datetime, time, timezone
from pathlib import Path
import pytest
import yaml

from common.publication_calendar import CUTOFF_ET, SessionCalendar, l2_known_from

REPO_ROOT = Path(__file__).resolve().parents[3]
SEED_PATH = REPO_ROOT / "analytics" / "dbt" / "seeds" / "seed_market_calendar.csv"
CASES_PATH = REPO_ROOT / "tests" / "fixtures" / "l2_cases.yaml"


@pytest.fixture(scope="module")
def calendar() -> SessionCalendar:
    return SessionCalendar.from_seed(SEED_PATH)


def load_l2_cases():
    with open(CASES_PATH, "r", encoding="utf-8") as f:
        cases = yaml.safe_load(f)
    return cases


@pytest.mark.parametrize("case", load_l2_cases(), ids=lambda c: f"{c['published_at_utc']}_{c['why']}")
def test_l2_cases(calendar: SessionCalendar, case: dict):
    pub_dt = datetime.fromisoformat(case["published_at_utc"].replace("Z", "+00:00"))
    expected_date = date.fromisoformat(case["expected"])
    actual_date = l2_known_from(pub_dt, calendar)
    assert actual_date == expected_date, f"Case failed: {case['why']} - expected {expected_date}, got {actual_date}"


def test_naive_datetime_rejected(calendar: SessionCalendar):
    naive_dt = datetime(2026, 10, 14, 12, 0, 0)
    with pytest.raises(ValueError, match="timezone|tzinfo|naive"):
        l2_known_from(naive_dt, calendar)


def test_out_of_range_raises(calendar: SessionCalendar):
    out_date_past = date(1989, 12, 29)
    out_date_future = date(2099, 1, 1)

    with pytest.raises(ValueError):
        calendar.is_session(out_date_past)
    with pytest.raises(ValueError):
        calendar.prev_session(out_date_past)
    with pytest.raises(ValueError):
        calendar.is_business_day("NYSE", out_date_past)
    with pytest.raises(ValueError):
        calendar.next_business_day("NYSE", out_date_past)
    with pytest.raises(ValueError):
        calendar.sessions_between(out_date_past, date(2026, 10, 14))

    with pytest.raises(ValueError):
        calendar.is_session(out_date_future)
    with pytest.raises(ValueError):
        calendar.prev_session(out_date_future)
    with pytest.raises(ValueError):
        calendar.is_business_day("NYSE", out_date_future)
    with pytest.raises(ValueError):
        calendar.next_business_day("NYSE", out_date_future)
    with pytest.raises(ValueError):
        calendar.sessions_between(date(2026, 10, 14), out_date_future)

    out_dt = datetime(1989, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        l2_known_from(out_dt, calendar)


def test_cutoff_et_constant():
    assert CUTOFF_ET == time(9, 0)


def test_session_calendar_methods(calendar: SessionCalendar):
    assert calendar.is_session(date(2026, 10, 13)) is True
    assert calendar.is_session(date(2026, 10, 17)) is False
    assert calendar.is_session(date(2026, 9, 7)) is False

    assert calendar.prev_session(date(2026, 10, 13)) == date(2026, 10, 12)
    assert calendar.prev_session(date(2026, 10, 12)) == date(2026, 10, 9)
    assert calendar.prev_session(date(2026, 9, 8)) == date(2026, 9, 4)
    assert calendar.prev_session(date(2026, 9, 7)) == date(2026, 9, 4)

    assert calendar.is_business_day("FED", date(2024, 10, 14)) is False
    assert calendar.is_business_day("NYSE", date(2024, 10, 14)) is True
    assert calendar.is_business_day("SIFMA", date(2024, 10, 14)) is False

    assert calendar.next_business_day("NYSE", date(2026, 10, 9)) == date(2026, 10, 12)
    assert calendar.next_business_day("FED", date(2024, 10, 11)) == date(2024, 10, 15)

    assert calendar.sessions_between(date(2026, 10, 9), date(2026, 10, 12)) == 1
    assert calendar.sessions_between(date(2026, 10, 12), date(2026, 10, 9)) == -1
    assert calendar.sessions_between(date(2026, 10, 13), date(2026, 10, 13)) == 0
    assert calendar.sessions_between(date(2026, 10, 9), date(2026, 10, 16)) == 5
