from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from lakehouse_power import power
from lakehouse_power.__main__ import main
from lakehouse_power.components import ANNOTATION_WOKE_AT, TRINO_BASE_URL
from lakehouse_power.keep_awake import in_window, parse_keep_awake
from lakehouse_power.power import reap, status

from tests.unit.lakehouse_power.test_power_wake_reap import FakeHttp, FakeKube  # noqa: E402

ICT = ZoneInfo("Asia/Ho_Chi_Minh")
W = parse_keep_awake("trino=Mon-Fri 08:00-20:00 Asia/Ho_Chi_Minh")["trino"]
TRINO_KEY = "deployment/alpha-data-trino-coordinator"


def _awake_kube(woke_at: datetime) -> FakeKube:
    return FakeKube({TRINO_KEY: {"replicas": 1, "ready_replicas": 1,
                                 "annotations": {ANNOTATION_WOKE_AT: woke_at.isoformat()}}})


def _idle_http() -> FakeHttp:
    return FakeHttp(responses={f"{TRINO_BASE_URL}/v1/query": []})


def test_parse_multi_and_empty():
    assert parse_keep_awake("") == {}
    assert parse_keep_awake("  ") == {}
    ws = parse_keep_awake("trino=Mon-Fri 08:00-20:00 Asia/Ho_Chi_Minh;spark=Sat-Sun 09:00-10:00 UTC")
    assert set(ws) == {"trino", "spark"}
    assert ws["trino"].days == frozenset({0, 1, 2, 3, 4})


def test_parse_day_list():
    ws = parse_keep_awake("spark=Sat,Sun 09:00-10:00 UTC")
    assert ws["spark"].days == frozenset({5, 6})


def test_parse_rejects_garbage():
    with pytest.raises(ValueError, match="trino"):
        parse_keep_awake("trino=Mon-Fri 8h-20h")


def test_parse_rejects_unknown_tz():
    with pytest.raises(ValueError, match="trino"):
        parse_keep_awake("trino=Mon-Fri 08:00-20:00 Nowhere/Land")


@pytest.mark.parametrize("hhmm,inside", [("07:59", False), ("08:00", True), ("19:59", True), ("20:00", False)])
def test_window_boundaries_ict(hhmm, inside):
    h, m = map(int, hhmm.split(":"))
    now = datetime(2026, 11, 16, h, m, tzinfo=ICT)
    assert in_window(W, now) is inside
    assert in_window(W, now.astimezone(timezone.utc)) is inside


def test_weekend_outside():
    assert in_window(W, datetime(2026, 11, 15, 10, 0, tzinfo=ICT)) is False


def test_utc_sunday_is_monday_ict():
    now = datetime(2026, 11, 15, 18, 0, tzinfo=timezone.utc)
    assert in_window(W, now) is False
    assert in_window(W, datetime(2026, 11, 16, 1, 0, tzinfo=timezone.utc)) is True


def test_reap_keep_awake_does_not_scale():
    now_dt = datetime(2026, 11, 16, 3, 0, tzinfo=timezone.utc)
    kube = _awake_kube(now_dt)
    assert reap("trino", kube, _idle_http(), idle_minutes=20, keep_awake=W, now=lambda: now_dt) == "keep-awake"
    assert kube.scale_log == []


def test_keep_awake_checked_before_annotation():
    now_dt = datetime(2026, 11, 16, 3, 0, tzinfo=timezone.utc)
    kube = FakeKube({TRINO_KEY: {"replicas": 1, "ready_replicas": 1, "annotations": {}}})
    assert reap("trino", kube, _idle_http(), idle_minutes=20, keep_awake=W, now=lambda: now_dt) == "keep-awake"
    assert kube.objects[TRINO_KEY]["annotations"] == {}


def test_asleep_wins_over_window():
    now_dt = datetime(2026, 11, 16, 3, 0, tzinfo=timezone.utc)
    kube = FakeKube({TRINO_KEY: {"replicas": 0, "ready_replicas": 0, "annotations": {}}})
    assert reap("trino", kube, _idle_http(), idle_minutes=20, keep_awake=W, now=lambda: now_dt) == "asleep"


def test_force_overrides_window():
    now_dt = datetime(2026, 11, 16, 3, 0, tzinfo=timezone.utc)
    kube = _awake_kube(now_dt)
    assert reap("trino", kube, _idle_http(), idle_minutes=20, keep_awake=W, force=True,
                now=lambda: now_dt) == "slept"
    assert kube.scale_log == [("alpha-data-trino-coordinator", 0)]


def test_outside_window_unchanged():
    now_dt = datetime(2026, 11, 16, 14, 0, tzinfo=timezone.utc)
    kube = _awake_kube(datetime(2026, 11, 16, 12, 0, tzinfo=timezone.utc))
    assert reap("trino", kube, _idle_http(), idle_minutes=20, keep_awake=W, now=lambda: now_dt) == "slept"
    kube2 = FakeKube({TRINO_KEY: {"replicas": 1, "ready_replicas": 1, "annotations": {}}})
    assert reap("trino", kube2, _idle_http(), idle_minutes=20, keep_awake=W, now=lambda: now_dt) == "annotated"


def test_status_reports_keep_awake():
    inside = datetime(2026, 11, 16, 3, 0, tzinfo=timezone.utc)
    outside = datetime(2026, 11, 16, 14, 0, tzinfo=timezone.utc)
    kube = _awake_kube(inside)
    assert status("trino", kube, _idle_http(), idle_minutes=20, keep_awake=W, now=lambda: inside)["keep_awake"] is True
    assert status("trino", kube, _idle_http(), idle_minutes=20, keep_awake=W, now=lambda: outside)["keep_awake"] is False
    assert status("trino", kube, _idle_http(), idle_minutes=20, now=lambda: inside)["keep_awake"] is False
    asleep = FakeKube({TRINO_KEY: {"replicas": 0, "ready_replicas": 0, "annotations": {}}})
    assert status("trino", asleep, _idle_http(), idle_minutes=20, keep_awake=W,
                  now=lambda: inside)["keep_awake"] is True


def test_cli_reads_keep_awake_env(monkeypatch, capsys):
    monkeypatch.setenv("LAKEHOUSE_POWER_ENABLED", "1")
    monkeypatch.setenv("KEEP_AWAKE", "trino=Mon-Fri 08:00-20:00 Asia/Ho_Chi_Minh")
    seen = {}

    def mock_reap(name, *args, **kwargs):
        seen[name] = kwargs.get("keep_awake")
        return "keep-awake" if kwargs.get("keep_awake") else "slept"

    monkeypatch.setattr(power, "reap", mock_reap)
    assert main(["reap", "all"]) == 0
    assert seen["spark"] is None
    assert seen["trino"] is not None and seen["trino"].start.hour == 8
    out = capsys.readouterr().out
    assert "trino: keep-awake" in out and "spark: slept" in out


def test_cli_keep_awake_default_empty(monkeypatch):
    monkeypatch.setenv("LAKEHOUSE_POWER_ENABLED", "1")
    monkeypatch.delenv("KEEP_AWAKE", raising=False)
    seen = {}
    monkeypatch.setattr(power, "reap", lambda name, *a, **k: seen.setdefault(name, k.get("keep_awake")) or "slept")
    assert main(["reap", "all"]) == 0
    assert seen == {"spark": None, "trino": None}


@pytest.mark.parametrize("spec", [
    "trino=Mon-Fri 22:00-06:00 Asia/Ho_Chi_Minh",
    "trino=Mon-Fri 08:00-08:00 Asia/Ho_Chi_Minh",
])
def test_parse_rejects_start_not_before_end(spec):
    from lakehouse_power.keep_awake import parse_keep_awake
    with pytest.raises(ValueError, match="trino"):
        parse_keep_awake(spec)
