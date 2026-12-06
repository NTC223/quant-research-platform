from pathlib import Path
import re
import sqlite3
import yaml

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
MACRO_FILE = DBT / "macros" / "calendar_neighbors.sql"
SCHEMA_FILE = DBT / "models" / "standardize" / "common" / "schema.yml"
MODELS_DIR = DBT / "models" / "standardize" / "common"


def test_macros_exist_and_declare_signatures() -> None:
    text = MACRO_FILE.read_text(encoding="utf-8")
    assert "{% macro trading_days() %}" in text
    assert "{% macro next_trading_day() %}" in text
    assert "{% macro next_business_day(publisher=none) %}" in text
    assert "{% macro prev_session() %}" in text


def test_trading_days_filters_sep_stocks_only() -> None:
    text = MACRO_FILE.read_text(encoding="utf-8")
    assert "ref('std_tx_daily_price_bar')" in text
    assert "ref('std_pd_security')" in text
    assert "issuer_category like '%Stock%'" in text


def test_legacy_models_are_removed() -> None:
    assert not (MODELS_DIR / "std_cm_trading_day.sql").exists(), "std_cm_trading_day.sql must be removed"
    assert not (MODELS_DIR / "std_cm_next_trading_day.sql").exists(), "std_cm_next_trading_day.sql must be removed"

    doc = yaml.safe_load(SCHEMA_FILE.read_text(encoding="utf-8"))
    model_names = {m["name"] for m in doc.get("models", [])}
    assert "std_cm_trading_day" not in model_names
    assert "std_cm_next_trading_day" not in model_names


def test_std_cm_session_calendar_drops_prev_and_next_session() -> None:
    session_sql = (MODELS_DIR / "std_cm_session_calendar.sql").read_text(encoding="utf-8")
    clean_sql = re.sub(r"--.*", "", session_sql)
    assert "prev_session" not in clean_sql
    assert "next_session" not in clean_sql


def test_std_cm_publisher_calendar_drops_next_business_day() -> None:
    pub_sql = (MODELS_DIR / "std_cm_publisher_calendar.sql").read_text(encoding="utf-8")
    clean_sql = re.sub(r"--.*", "", pub_sql)
    assert "next_business_day" not in clean_sql


def test_prev_session_semantics() -> None:
    con = sqlite3.connect(":memory:")
    con.execute("create table session_cal (calendar_date text, is_session integer)")
    rows = [
        ("2026-09-04", 1),
        ("2026-09-05", 0),
        ("2026-09-06", 0),
        ("2026-09-07", 0),
        ("2026-09-08", 1),
        ("2026-09-09", 1),
    ]
    con.executemany("insert into session_cal values (?, ?)", rows)

    query = """
    select
        calendar_date,
        is_session,
        max(case when is_session then calendar_date end) over (
            order by calendar_date
            rows between unbounded preceding and 1 preceding
        ) as prev_session
    from session_cal
    order by calendar_date
    """
    res = con.execute(query).fetchall()
    assert res == [
        ("2026-09-04", 1, None),
        ("2026-09-05", 0, "2026-09-04"),
        ("2026-09-06", 0, "2026-09-04"),
        ("2026-09-07", 0, "2026-09-04"),
        ("2026-09-08", 1, "2026-09-04"),
        ("2026-09-09", 1, "2026-09-08"),
    ]


def test_next_business_day_semantics() -> None:
    con = sqlite3.connect(":memory:")
    con.execute("create table pub_cal (calendar text, calendar_date text, is_business_day integer)")
    rows = [
        ("FED", "2026-09-04", 1),
        ("FED", "2026-09-05", 0),
        ("FED", "2026-09-06", 0),
        ("FED", "2026-09-07", 0),
        ("FED", "2026-09-08", 1),
    ]
    con.executemany("insert into pub_cal values (?, ?, ?)", rows)

    query = """
    select
        calendar,
        calendar_date,
        is_business_day,
        min(case when is_business_day then calendar_date end) over (
            partition by calendar
            order by calendar_date
            rows between 1 following and unbounded following
        ) as next_business_day
    from pub_cal
    order by calendar_date
    """
    res = con.execute(query).fetchall()
    assert res == [
        ("FED", "2026-09-04", 1, "2026-09-08"),
        ("FED", "2026-09-05", 0, "2026-09-08"),
        ("FED", "2026-09-06", 0, "2026-09-08"),
        ("FED", "2026-09-07", 0, "2026-09-08"),
        ("FED", "2026-09-08", 1, None),
    ]


def test_next_trading_day_semantics() -> None:
    con = sqlite3.connect(":memory:")
    con.execute("create table calendar_spine (calendar_date text, is_trading_day integer)")
    rows = [
        ("2026-09-04", 1),
        ("2026-09-05", 0),
        ("2026-09-06", 0),
        ("2026-09-07", 0),
        ("2026-09-08", 1),
    ]
    con.executemany("insert into calendar_spine values (?, ?)", rows)

    query = """
    select
        calendar_date,
        min(case when is_trading_day then calendar_date end) over (
            order by calendar_date
            rows between current row and unbounded following
        ) as next_trading_day
    from calendar_spine
    order by calendar_date
    """
    res = con.execute(query).fetchall()
    assert res == [
        ("2026-09-04", "2026-09-04"),
        ("2026-09-05", "2026-09-08"),
        ("2026-09-06", "2026-09-08"),
        ("2026-09-07", "2026-09-08"),
        ("2026-09-08", "2026-09-08"),
    ]
