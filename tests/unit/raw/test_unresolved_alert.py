import datetime as dt

from pipelines.raw.unresolved_alert import unresolved_alerts

RUN = dt.date(2026, 10, 29)
SLOT = "sharadar_1745"


def row(table: str, delivered: int, unresolved: int, run_date: dt.date = RUN, slot_id: str = SLOT) -> dict:
    return {"target_table": table, "run_date": run_date, "slot_id": slot_id,
            "rows_delivered": delivered, "rows_unresolved": unresolved}


def test_incident_of_2026_10_30_alerts() -> None:
    alerts = unresolved_alerts([row("raw.raw_sharadar_daily", 5500, 5496)], RUN, SLOT)
    assert [a.target_table for a in alerts] == ["raw.raw_sharadar_daily"]
    assert alerts[0].rows_unresolved == 5496
    assert alerts[0].share > 0.99


def test_baseline_shares_measured_on_the_rebuilt_warehouse_stay_silent() -> None:
    rows = [
        row("raw.raw_sharadar_actions", 357845, 4272),
        row("raw.raw_sharadar_events", 987504, 9934),
        row("raw.raw_sharadar_fundamentals", 1022478, 1890),
        row("raw.raw_sharadar_insiders", 5662642, 82839),
        row("raw.raw_sharadar_holdings_ticker", 522350, 296133),
        row("raw.raw_sharadar_daily", 13793712, 585),
    ]
    assert unresolved_alerts(rows, RUN, SLOT) == []


def test_holdings_ticker_alerts_above_its_own_baseline() -> None:
    alerts = unresolved_alerts([row("raw.raw_sharadar_holdings_ticker", 1000, 950)], RUN, SLOT)
    assert [a.target_table for a in alerts] == ["raw.raw_sharadar_holdings_ticker"]


def test_small_delivery_does_not_alert_on_share_alone() -> None:
    assert unresolved_alerts([row("raw.raw_sharadar_actions", 10, 9)], RUN, SLOT) == []


def test_only_the_given_run_and_slot_count() -> None:
    rows = [
        row("raw.raw_sharadar_daily", 5500, 5496, run_date=dt.date(2026, 10, 28)),
        row("raw.raw_sharadar_daily", 5500, 5496, slot_id="manual"),
    ]
    assert unresolved_alerts(rows, RUN, SLOT) == []


def test_zero_delivered_is_silent() -> None:
    assert unresolved_alerts([row("raw.raw_sharadar_daily", 0, 0)], RUN, SLOT) == []
