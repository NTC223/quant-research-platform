from __future__ import annotations

from datetime import date, datetime, timezone
import pytest

from pipelines.raw.scd2.units import (
    Delivery,
    delivery_order_key,
    fingerprint,
    first_changed_date,
    group_units,
    parse_legacy_log_key,
    unit_scope_keys,
)


def test_order_by_finished_at() -> None:
    t1 = datetime(2026, 10, 30, 10, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 10, 30, 11, 0, tzinfo=timezone.utc)

    d1 = Delivery(
        run_date=date(2026, 10, 30),
        slot_id="manual",
        mode="incremental",
        scope_keys=(),
        finished_at=t1,
        pulled_at=None,
        window_floor=None,
        path="landing/sharadar/sep/dt=2026-10-30/incremental/1.csv",
    )
    d2 = Delivery(
        run_date=date(2026, 10, 30),
        slot_id="manual",
        mode="backfill",
        scope_keys=(),
        finished_at=t2,
        pulled_at=None,
        window_floor=None,
        path="landing/sharadar/sep/dt=2026-10-30/backfill/2.csv",
    )

    assert delivery_order_key(d1) < delivery_order_key(d2)
    assert sorted([d2, d1], key=delivery_order_key) == [d1, d2]


def test_order_fallback_when_missing() -> None:
    p1 = datetime(2026, 10, 30, 8, 0, tzinfo=timezone.utc)
    p2 = datetime(2026, 10, 30, 9, 0, tzinfo=timezone.utc)

    d_pull1 = Delivery(
        run_date=date(2026, 10, 30),
        slot_id="sharadar_1745",
        mode="incremental",
        scope_keys=(),
        finished_at=None,
        pulled_at=p1,
        window_floor=None,
        path="p1",
    )
    d_pull2 = Delivery(
        run_date=date(2026, 10, 30),
        slot_id="manual",
        mode="backfill",
        scope_keys=(),
        finished_at=None,
        pulled_at=p2,
        window_floor=None,
        path="p2",
    )
    assert delivery_order_key(d_pull1) < delivery_order_key(d_pull2)
    assert sorted([d_pull2, d_pull1], key=delivery_order_key) == [d_pull1, d_pull2]

    d_bf = Delivery(
        run_date=date(2026, 10, 30),
        slot_id="slot_z",
        mode="backfill",
        scope_keys=(),
        finished_at=None,
        pulled_at=None,
        window_floor=None,
        path="p_bf",
    )
    d_incr = Delivery(
        run_date=date(2026, 10, 30),
        slot_id="slot_a",
        mode="incremental",
        scope_keys=(),
        finished_at=None,
        pulled_at=None,
        window_floor=None,
        path="p_incr",
    )
    assert delivery_order_key(d_bf) < delivery_order_key(d_incr)
    assert sorted([d_incr, d_bf], key=delivery_order_key) == [d_bf, d_incr]

    d_slot_a = Delivery(
        run_date=date(2026, 10, 30),
        slot_id="slot_a",
        mode="incremental",
        scope_keys=(),
        finished_at=None,
        pulled_at=None,
        window_floor=None,
        path="p_a",
    )
    d_slot_b = Delivery(
        run_date=date(2026, 10, 30),
        slot_id="slot_b",
        mode="incremental",
        scope_keys=(),
        finished_at=None,
        pulled_at=None,
        window_floor=None,
        path="p_b",
    )
    assert delivery_order_key(d_slot_a) < delivery_order_key(d_slot_b)


def test_group_by_date_ignores_slot() -> None:
    t1 = datetime(2026, 10, 30, 10, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 10, 30, 11, 0, tzinfo=timezone.utc)
    t3 = datetime(2026, 10, 31, 9, 0, tzinfo=timezone.utc)

    d1 = Delivery(
        run_date=date(2026, 10, 30),
        slot_id="manual",
        mode="backfill",
        scope_keys=(),
        finished_at=t1,
        pulled_at=None,
        window_floor=None,
        path="p1",
    )
    d2 = Delivery(
        run_date=date(2026, 10, 30),
        slot_id="sharadar_1745",
        mode="incremental",
        scope_keys=(),
        finished_at=t2,
        pulled_at=None,
        window_floor=None,
        path="p2",
    )
    d3 = Delivery(
        run_date=date(2026, 10, 31),
        slot_id="sharadar_1745",
        mode="incremental",
        scope_keys=(),
        finished_at=t3,
        pulled_at=None,
        window_floor=None,
        path="p3",
    )

    grouped = group_units([d2, d3, d1])
    assert list(grouped.keys()) == [date(2026, 10, 30), date(2026, 10, 31)]
    assert grouped[date(2026, 10, 30)] == [d1, d2]
    assert grouped[date(2026, 10, 31)] == [d3]


def test_unit_scope_empty_dominates() -> None:
    def _make(scopes: tuple[str, ...]) -> Delivery:
        return Delivery(
            run_date=date(2026, 10, 30),
            slot_id="manual",
            mode="incremental",
            scope_keys=scopes,
            finished_at=None,
            pulled_at=None,
            window_floor=None,
            path="",
        )

    assert unit_scope_keys([_make(()), _make(("A",))]) == []

    assert unit_scope_keys([_make(("B",)), _make(("A",))]) == ["A", "B"]

    assert unit_scope_keys([]) == []


def test_first_changed_new_slot_same_day() -> None:
    t1 = datetime(2026, 10, 30, 10, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 10, 30, 11, 0, tzinfo=timezone.utc)

    logged = {
        date(2026, 10, 30): {"manual|backfill": t1.isoformat()}
    }

    d1 = Delivery(
        run_date=date(2026, 10, 30),
        slot_id="manual",
        mode="backfill",
        scope_keys=(),
        finished_at=t1,
        pulled_at=None,
        window_floor=None,
        path="p1",
    )
    d2 = Delivery(
        run_date=date(2026, 10, 30),
        slot_id="sharadar_1745",
        mode="incremental",
        scope_keys=(),
        finished_at=t2,
        pulled_at=None,
        window_floor=None,
        path="p2",
    )

    landing = {date(2026, 10, 30): [d1, d2]}
    assert first_changed_date(landing, logged) == date(2026, 10, 30)


def test_first_changed_old_day() -> None:
    t1 = datetime(2026, 10, 30, 10, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 11, 1, 10, 0, tzinfo=timezone.utc)
    t3 = datetime(2026, 11, 2, 10, 0, tzinfo=timezone.utc)
    t_new = datetime(2026, 10, 31, 10, 0, tzinfo=timezone.utc)

    logged = {
        date(2026, 10, 30): {"manual|backfill": t1.isoformat()},
        date(2026, 11, 1): {"manual|incremental": t2.isoformat()},
        date(2026, 11, 2): {"manual|incremental": t3.isoformat()},
    }

    landing = {
        date(2026, 10, 30): [
            Delivery(date(2026, 10, 30), "manual", "backfill", (), t1, None, None, "p1")
        ],
        date(2026, 10, 31): [
            Delivery(date(2026, 10, 31), "manual", "incremental", (), t_new, None, None, "p_new")
        ],
        date(2026, 11, 1): [
            Delivery(date(2026, 11, 1), "manual", "incremental", (), t2, None, None, "p2")
        ],
        date(2026, 11, 2): [
            Delivery(date(2026, 11, 2), "manual", "incremental", (), t3, None, None, "p3")
        ],
    }

    assert first_changed_date(landing, logged) == date(2026, 10, 31)


def test_mtime_irrelevant() -> None:
    t1 = datetime(2026, 10, 30, 10, 0, tzinfo=timezone.utc)
    logged = {
        date(2026, 10, 30): {"manual|backfill": t1.isoformat()}
    }
    landing = {
        date(2026, 10, 30): [
            Delivery(date(2026, 10, 30), "manual", "backfill", (), t1, None, None, "new_path_after_restore")
        ]
    }
    assert first_changed_date(landing, logged) is None


def test_parse_legacy_log_key() -> None:
    assert parse_legacy_log_key("backfill+incremental", "sharadar_1745") == [
        ("sharadar_1745", "backfill"),
        ("sharadar_1745", "incremental"),
    ]
    assert parse_legacy_log_key("backfill+incremental", None) == [
        ("manual", "backfill"),
        ("manual", "incremental"),
    ]
    assert parse_legacy_log_key("incremental", None) == [
        ("manual", "incremental"),
    ]


def test_delivery_from_marker() -> None:
    marker_full = {
        "run_date": "2026-10-30",
        "slot_id": "sharadar_1745",
        "mode": "incremental",
        "scope_keys": ["CPI", "GDP"],
        "finished_at": "2026-10-30T10:00:00+00:00",
        "pulled_at": "2026-10-30T09:30:00+00:00",
        "window_floor": "2026-10-25",
    }
    d_full = Delivery.from_marker(marker_full, "s3://landing/path/_SUCCESS.json")
    assert d_full.run_date == date(2026, 10, 30)
    assert d_full.slot_id == "sharadar_1745"
    assert d_full.mode == "incremental"
    assert d_full.scope_keys == ("CPI", "GDP")
    assert d_full.finished_at == datetime(2026, 10, 30, 10, 0, tzinfo=timezone.utc)
    assert d_full.pulled_at == datetime(2026, 10, 30, 9, 30, tzinfo=timezone.utc)
    assert d_full.window_floor == date(2026, 10, 25)
    assert d_full.path == "s3://landing/path/_SUCCESS.json"

    marker_minimal = {
        "run_date": "2026-10-30",
        "mode": "backfill",
    }
    d_min = Delivery.from_marker(marker_minimal, "landing/dt=2026-10-30/backfill/_SUCCESS.json")
    assert d_min.slot_id == "manual"
    assert d_min.scope_keys == ()
    assert d_min.finished_at is None
    assert d_min.pulled_at is None
    assert d_min.window_floor is None


def test_fingerprint() -> None:
    t1 = datetime(2026, 10, 30, 10, 0, tzinfo=timezone.utc)
    d1 = Delivery(
        run_date=date(2026, 10, 30),
        slot_id="manual",
        mode="backfill",
        scope_keys=(),
        finished_at=t1,
        pulled_at=None,
        window_floor=None,
        path="",
    )
    d2 = Delivery(
        run_date=date(2026, 10, 30),
        slot_id="sharadar_1745",
        mode="incremental",
        scope_keys=(),
        finished_at=None,
        pulled_at=None,
        window_floor=None,
        path="",
    )
    fp = fingerprint([d1, d2])
    assert fp == {
        "manual|backfill": t1.isoformat(),
        "sharadar_1745|incremental": "null",
    }


def test_first_changed_logged_date_not_in_landing(caplog: pytest.LogCaptureFixture) -> None:
    t1 = datetime(2026, 10, 30, 10, 0, tzinfo=timezone.utc)
    logged = {
        date(2026, 10, 29): {"manual|backfill": t1.isoformat()},
        date(2026, 10, 30): {"manual|backfill": t1.isoformat()},
    }
    landing = {
        date(2026, 10, 30): [
            Delivery(date(2026, 10, 30), "manual", "backfill", (), t1, None, None, "p1")
        ]
    }
    assert first_changed_date(landing, logged) is None
