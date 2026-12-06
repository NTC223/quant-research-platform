import datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo
import pytest

from common.publication_calendar import ET_ZONE, SessionCalendar
from app.pool.session import (
    DEFAULT_CALENDAR_SEED_PATH,
    GIO_CHOT,
    HAN,
    Night,
    _resolve_default_calendar_seed,
    finalize_night,
    get_calendar,
    night_for_build,
)


@pytest.fixture(scope="module")
def cal() -> SessionCalendar:
    return SessionCalendar.from_seed(DEFAULT_CALENDAR_SEED_PATH)


def test_constants_and_dataclass():
    assert GIO_CHOT == dt.time(9, 5)
    assert HAN == dt.time(9, 30)

    night = Night(session_d=dt.date(2026, 10, 16), target=dt.date(2026, 10, 19))
    assert night.session_d == dt.date(2026, 10, 16)
    assert night.target == dt.date(2026, 10, 19)
    with pytest.raises(Exception):
        night.session_d = dt.date(2026, 10, 17)


def test_saturday_evening_is_friday_night(cal: SessionCalendar):
    sat_evening = dt.datetime(2026, 10, 24, 20, 0, tzinfo=ET_ZONE)
    night = night_for_build(sat_evening, cal)
    assert night == Night(session_d=dt.date(2026, 10, 23), target=dt.date(2026, 10, 26))


def test_holiday_monday_evening_is_friday_night(cal: SessionCalendar):
    mon_holiday = dt.datetime(2026, 1, 19, 20, 0, tzinfo=ET_ZONE)
    night = night_for_build(mon_holiday, cal)
    assert night == Night(session_d=dt.date(2026, 1, 16), target=dt.date(2026, 1, 20))


def test_friday_night_targets_next_monday(cal: SessionCalendar):
    fri_night = dt.datetime(2026, 10, 16, 18, 0, tzinfo=ET_ZONE)
    night = night_for_build(fri_night, cal)
    assert night == Night(session_d=dt.date(2026, 10, 16), target=dt.date(2026, 10, 19))


def test_monday_holiday_no_finalize(cal: SessionCalendar):
    res = finalize_night(dt.date(2026, 1, 19), cal)
    assert res is None


def test_tuesday_after_holiday_finalizes_friday_night(cal: SessionCalendar):
    res = finalize_night(dt.date(2026, 1, 20), cal)
    assert res == Night(session_d=dt.date(2026, 1, 16), target=dt.date(2026, 1, 20))


def test_before_1730_belongs_to_previous_night(cal: SessionCalendar):
    before = dt.datetime(2026, 10, 16, 17, 29, 59, tzinfo=ET_ZONE)
    night_before = night_for_build(before, cal)
    assert night_before == Night(session_d=dt.date(2026, 10, 15), target=dt.date(2026, 10, 16))

    at_boundary = dt.datetime(2026, 10, 16, 17, 30, 0, tzinfo=ET_ZONE)
    night_at = night_for_build(at_boundary, cal)
    assert night_at == Night(session_d=dt.date(2026, 10, 16), target=dt.date(2026, 10, 19))


def test_dst_boundary(cal: SessionCalendar):
    t1_utc = dt.datetime(2026, 11, 1, 5, 0, tzinfo=dt.timezone.utc)
    night1 = night_for_build(t1_utc, cal)
    assert night1 == Night(session_d=dt.date(2026, 10, 30), target=dt.date(2026, 11, 2))

    t2_utc = dt.datetime(2026, 11, 1, 7, 0, tzinfo=dt.timezone.utc)
    night2 = night_for_build(t2_utc, cal)
    assert night2 == Night(session_d=dt.date(2026, 10, 30), target=dt.date(2026, 11, 2))

    t3 = dt.datetime(2026, 11, 2, 8, 30, tzinfo=ET_ZONE)
    night3 = night_for_build(t3, cal)
    assert night3 == Night(session_d=dt.date(2026, 10, 30), target=dt.date(2026, 11, 2))

    final = finalize_night(dt.date(2026, 11, 2), cal)
    assert final == Night(session_d=dt.date(2026, 10, 30), target=dt.date(2026, 11, 2))


def test_default_calendar():
    c = get_calendar()
    assert isinstance(c, SessionCalendar)

    fri = dt.datetime(2026, 10, 16, 18, 0, tzinfo=ET_ZONE)
    night = night_for_build(fri)
    assert night == Night(session_d=dt.date(2026, 10, 16), target=dt.date(2026, 10, 19))

    final = finalize_night(dt.date(2026, 10, 19))
    assert final == Night(session_d=dt.date(2026, 10, 16), target=dt.date(2026, 10, 19))


def test_resolve_default_calendar_seed_shallow_path(monkeypatch, tmp_path):
    shallow_file = Path("/app/app/pool/session.py")

    monkeypatch.delenv("CALENDAR_SEED_PATH", raising=False)
    seed = _resolve_default_calendar_seed(file=shallow_file)
    assert seed == Path("/workspace/analytics/dbt/seeds/seed_market_calendar.csv")

    monkeypatch.setattr("app.pool.session.__file__", "/app/app/pool/session.py")
    seed_from_file_var = _resolve_default_calendar_seed()
    assert seed_from_file_var == Path("/workspace/analytics/dbt/seeds/seed_market_calendar.csv")

    custom_seed = tmp_path / "custom_seed.csv"
    custom_seed.touch()
    monkeypatch.setenv("CALENDAR_SEED_PATH", str(custom_seed))
    seed_env = _resolve_default_calendar_seed(file=shallow_file)
    assert seed_env == custom_seed


def test_resolve_default_calendar_seed_with_env(monkeypatch, tmp_path):
    env_seed = tmp_path / "env_calendar.csv"
    env_seed.touch()
    monkeypatch.setenv("CALENDAR_SEED_PATH", str(env_seed))
    assert _resolve_default_calendar_seed() == env_seed


def test_resolve_default_calendar_seed_deep_parents(monkeypatch, tmp_path):
    repo_root = tmp_path / "deep_repo"
    seed_file = repo_root / "analytics" / "dbt" / "seeds" / "seed_market_calendar.csv"
    seed_file.parent.mkdir(parents=True)
    seed_file.touch()

    deep_source = repo_root / "a" / "b" / "c" / "d" / "e" / "f" / "session.py"
    monkeypatch.delenv("CALENDAR_SEED_PATH", raising=False)
    resolved = _resolve_default_calendar_seed(file=deep_source)
    assert resolved == seed_file


def test_get_calendar_missing_file_raises_clear_error(monkeypatch, tmp_path):
    missing = tmp_path / "missing_seed.csv"
    with pytest.raises(FileNotFoundError, match="Không tìm thấy file seed lịch thị trường"):
        get_calendar(missing)

    monkeypatch.delenv("CALENDAR_SEED_PATH", raising=False)
    monkeypatch.setattr("app.pool.session.DEFAULT_CALENDAR_SEED_PATH", missing)
    with pytest.raises(FileNotFoundError) as exc_info:
        get_calendar()
    err_str = str(exc_info.value)
    assert "CALENDAR_SEED_PATH" in err_str
    assert "analytics/dbt/seeds/seed_market_calendar.csv" in err_str
    assert "/workspace/analytics/dbt/seeds/seed_market_calendar.csv" in err_str

