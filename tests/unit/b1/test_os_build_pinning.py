import datetime as dt
import inspect
import pytest

from alpha_engine import iceberg_reader


def test_all_three_loaders_accept_an_explicit_build_id():
    for fn in (iceberg_reader.load_fields,
               iceberg_reader.load_universe_membership,
               iceberg_reader.load_trading_days):
        params = inspect.signature(fn).parameters
        assert "build_id" in params, f"{fn.__name__} thiếu tham số build_id"
        assert params["build_id"].default is None, f"{fn.__name__}: build_id phải mặc định None"


def test_explicit_build_id_is_used_instead_of_latest(monkeypatch):
    from pipelines.modeling import build_log

    calls = {"latest": 0}

    def _fake_latest(catalog):
        calls["latest"] += 1
        return build_log.BuildRow("BUILD_LATEST", dt.datetime.now(dt.timezone.utc), {}, {}, {})

    asked = {}

    def _fake_by_id(catalog, build_id):
        asked["build_id"] = build_id
        return build_log.BuildRow(
            build_id,
            dt.datetime.now(dt.timezone.utc),
            {t: 1 for t in iceberg_reader.ENGINE_TABLES},
            {},
            {},
        )

    monkeypatch.setattr(build_log, "latest_build", _fake_latest)
    monkeypatch.setattr(build_log, "build_by_id", _fake_by_id)

    class _Scan:
        def __init__(self, selected_fields=None):
            self.selected_fields = selected_fields

        def to_arrow(self):
            import pyarrow as pa
            cols = {"date": [], "security_id": [], "in_top3000": [], "dollar_volume_rank": []}
            if self.selected_fields:
                for f in self.selected_fields:
                    if f not in cols:
                        cols[f] = []
                return pa.table({f: cols[f] for f in self.selected_fields})
            return pa.table(cols)

    class _Tbl:
        def scan(self, **kw):
            return _Scan(kw.get("selected_fields"))

    class _Cat:
        def load_table(self, name):
            return _Tbl()

    iceberg_reader.load_universe_membership(
        _Cat(), dt.date(2020, 1, 1), dt.date(2020, 2, 1), build_id="BUILD_IS")

    assert asked["build_id"] == "BUILD_IS"
    assert calls["latest"] == 0, "truyền build_id rồi mà vẫn đi hỏi latest -> ghim vô nghĩa"


def test_execute_os_loads_universe_membership_with_basket_column(monkeypatch):
    import sys
    from unittest.mock import MagicMock
    if "asyncpg" not in sys.modules:
        try:
            import asyncpg  # noqa: F401
        except ImportError:
            sys.modules["asyncpg"] = MagicMock()

    import asyncio
    import polars as pl
    from app.services import backtest as bt
    from alpha_dsl.registry import OPERATOR_REGISTRY_VERSION
    from alpha_dsl.serde import DSL_VERSION

    days = [dt.date(2018, 1, 1) + dt.timedelta(days=i) for i in range(3000)]
    seen = {}

    def _spy_load_membership(catalog, win_start, end_date, build=None, *, build_id=None, columns=("in_top3000",)):
        seen["columns"] = columns
        seen["build_id"] = build_id or (build.data_build_id if build else None)
        raise RuntimeError("stop-after-membership")

    def _fake_load_fields(catalog, fields, win_start, end_date, build=None, *, build_id=None):
        df = pl.DataFrame({
            "date": [win_start],
            "security_id": ["A"],
            "close": [1.0],
            "returns": [0.01],
        })
        return df, object()

    from pipelines.modeling import build_log
    fake_build = build_log.BuildRow("BUILD_OS", dt.datetime.now(dt.timezone.utc), {}, {}, {})
    monkeypatch.setattr(build_log, "build_by_id", lambda cat, bid: fake_build)
    monkeypatch.setattr(bt, "load_universe_membership", _spy_load_membership)
    monkeypatch.setattr(bt, "load_fields", _fake_load_fields)
    monkeypatch.setattr(bt, "load_trading_days", lambda *a, **k: days)
    monkeypatch.setattr(bt, "load_catalog", lambda _n: object())

    art = {
        "dsl_version": DSL_VERSION,
        "operator_registry_version": OPERATOR_REGISTRY_VERSION,
        "dependencies": {"fields": ["close"], "lookback_days": 5},
        "dag": {"outputs": {"alpha": "n1"}, "nodes": {}},
    }

    svc = bt.BacktestService()
    with pytest.raises(RuntimeError, match="stop-after-membership"):
        asyncio.run(svc.execute_os(run_id=1, artifact=art, settings={"universe": "TOP200"}, build_id="BUILD_OS"))

    assert "in_top200" in seen["columns"]
    assert seen["build_id"] == "BUILD_OS"

