import datetime as dt

import polars as pl
import pytest
from pathlib import Path

from alpha_dsl import compile_alpha, load_catalog_dir
from alpha_engine import BASIS_PRICE_COL, BASIS_SPLIT_COL

from app.pool import runner as runner_mod
from app.pool.runner import PoolRunSummary, usage_delta, run_pool

LOGICAL_DATE = dt.date(2026, 1, 15)
PREV_DATE = dt.date(2026, 1, 14)


class FakeConn:
    def __init__(self, live_rows):
        self.statements: list[str] = []
        self.executed: list[tuple] = []
        self.in_tx = False
        self._live_rows = live_rows

    def transaction(self):
        conn = self

        class _Tx:
            async def __aenter__(self):
                conn.in_tx = True
                return conn

            async def __aexit__(self, *exc):
                conn.in_tx = False

        return _Tx()

    async def execute(self, sql, *args):
        assert self.in_tx, "mọi ghi phải nằm trong transaction"
        self.statements.append(sql)
        self.executed.append((sql, *args))

    async def fetchval(self, sql, *args):
        assert self.in_tx, "mọi đọc-để-ghi phải nằm trong transaction"
        self.statements.append(sql)
        self.executed.append((sql, *args))
        return 1

    async def fetch(self, sql, *args):
        self.statements.append(sql)
        self.executed.append((sql, *args))
        if "pool.member" in sql or (("alpha_legacy_state" in sql or "alpha_state" in sql) and ("status = 'live'" in sql or "state = 'live'" in sql)):
            return self._live_rows
        if "alpha_tracking" in sql:
            return []
        raise AssertionError(f"unexpected fetch: {sql}")


def _live_row(
    alpha_id: str = "1",
    source: str = "rank(close)",
    *,
    universe: str | None = "STUB5",
    settings: dict | None = None,
) -> dict:
    artifact = compile_alpha(
        source, alpha_id, field_catalog=load_catalog_dir(Path(__file__).resolve().parents[4] / "configs" / "fields")
    ).to_dict()
    if settings is None:
        settings = {"pasteurize": "off"}
    return {
        "id": int(alpha_id),
        "raw_code": source,
        "code": {"artifact": artifact, "is_valid": True, "diagnostics": []},
        "current_holdings": None,
        "settings": settings,
        "universe": universe,
    }


def _conn_with_live_rows(rows: list[dict]) -> FakeConn:
    return FakeConn(rows)


def _conn_with_live_alphas(alpha_sources: dict[str, str]) -> FakeConn:
    rows = [_live_row(aid, src) for aid, src in alpha_sources.items()]
    return FakeConn(rows)


def _install_iceberg_stubs(monkeypatch, symbols=("A", "B", "C"), outside=()):
    def fake_load_catalog(name):
        return "fake-catalog"

    def fake_load_trading_days(catalog, win_start, end_date):
        return [PREV_DATE, LOGICAL_DATE]

    def fake_load_fields(catalog, fields, start, end, build_id=None):
        n = len(symbols)
        data = {
            "date": [PREV_DATE] * n + [LOGICAL_DATE] * n,
            "security_id": list(symbols) + list(symbols),
        }
        for f in fields:
            prev_vals = [1.0 + i for i in range(n)] if f != "returns" else [0.01 * (i + 1) for i in range(n)]
            logical_vals = [1.0 + (n - 1 - i) for i in range(n)] if f != "returns" else [0.01 * (n - i) for i in range(n)]
            data[f] = prev_vals + logical_vals
        return pl.DataFrame(data).with_columns(
            pl.lit(1.0).alias(BASIS_PRICE_COL), pl.lit(1.0).alias(BASIS_SPLIT_COL)), None

    def fake_load_universe_membership(catalog, start, end, build_id=None, columns=("in_top3000",)):
        n = len(symbols)
        data = {
            "date": [PREV_DATE] * n + [LOGICAL_DATE] * n,
            "security_id": list(symbols) + list(symbols),
            "in_top3000": [s not in outside for s in symbols] * 2,
        }
        for col in columns:
            if col not in data:
                data[col] = [s not in outside for s in symbols] * 2
        return pl.DataFrame(data)


    monkeypatch.setattr(runner_mod, "load_catalog", fake_load_catalog)
    monkeypatch.setattr(runner_mod, "load_trading_days", fake_load_trading_days)
    monkeypatch.setattr(runner_mod, "load_fields", fake_load_fields)
    monkeypatch.setattr(runner_mod, "load_universe_membership", fake_load_universe_membership)


@pytest.mark.asyncio
async def test_empty_pool_completes_without_error(monkeypatch):
    _install_iceberg_stubs(monkeypatch)
    summary = await run_pool(_conn_with_live_alphas({}), LOGICAL_DATE, "b1")
    assert isinstance(summary, PoolRunSummary)
    assert summary.alphas_total == 0
    assert summary.alphas_failed == 0


@pytest.mark.asyncio
async def test_group_load_failure_fails_every_alpha_in_group_not_crash(monkeypatch):
    _install_iceberg_stubs(monkeypatch)

    def broken_load_fields(catalog, fields, start, end, build_id=None):
        raise ValueError("no snapshot carries data_build_id=BOGUS")

    monkeypatch.setattr(runner_mod, "load_fields", broken_load_fields)

    conn = _conn_with_live_alphas({"1": "rank(close)", "2": "rank(volume)"})
    summary = await run_pool(conn, LOGICAL_DATE, "BOGUS")
    assert summary.alphas_ok == 0
    assert summary.alphas_failed == 2


@pytest.mark.asyncio
async def test_alpha_live_without_os_validation_settings_fails_not_defaults(monkeypatch):
    _install_iceberg_stubs(monkeypatch)
    conn = _conn_with_live_alphas({"1": "rank(close)"})
    conn._live_rows[0]["settings"] = None
    summary = await run_pool(conn, LOGICAL_DATE, "b1")
    assert summary.alphas_ok == 0
    assert summary.alphas_failed == 1


@pytest.mark.asyncio
async def test_one_bad_alpha_does_not_stop_the_others(monkeypatch):
    _install_iceberg_stubs(monkeypatch)
    conn = _conn_with_live_alphas({"1": "rank(close)", "2": "rank(volume)"})
    summary = await run_pool(conn, LOGICAL_DATE, "b1", _fail_on={"2"})
    assert summary.alphas_ok == 1
    assert summary.alphas_failed == 1


@pytest.mark.asyncio
async def test_merged_collect_failure_falls_back_to_slow_path_and_counts_it(monkeypatch):
    _install_iceberg_stubs(monkeypatch)
    conn = _conn_with_live_alphas({"1": "rank(close)", "2": "rank(volume)"})
    summary = await run_pool(conn, LOGICAL_DATE, "b1", _fail_merged=True)
    assert summary.slow_path_runs == 1
    assert summary.alphas_ok + summary.alphas_failed == 2


def test_cpu_delta_measures_work_not_wall_clock_sleep():
    import time

    with usage_delta() as cpu:
        time.sleep(0.05)
    idle = cpu().cpu_usage_pct

    with usage_delta() as cpu:
        sum(i * i for i in range(2_000_000))
    busy = cpu().cpu_usage_pct

    assert busy > idle
    assert busy < 99999.99
    assert cpu().peak_rss_mb is None and cpu().wall_seconds > 0


@pytest.mark.asyncio
async def test_alpha_live_without_resolvable_universe_fails_not_skipped(monkeypatch):
    conn = _conn_with_live_rows([_live_row(alpha_id="9", universe=None, settings={"universe": None})])
    summary = await run_pool(conn, dt.date(2026, 3, 2), "build-1")
    assert summary.alphas_failed == 1
    assert summary.alphas_ok == 0
    assert any("universe" in str(c) for c in conn.executed)


@pytest.mark.asyncio
async def test_pool_restricts_signal_and_keeps_real_returns(monkeypatch):
    _install_iceberg_stubs(monkeypatch, outside=("C",))
    seen = {}
    real_finish = runner_mod._finish_one_alpha

    async def spy(conn, alpha_id, logical_date, frame_out, settings, returns_today, *rest):
        seen["frame"], seen["returns_today"] = frame_out, returns_today
        return await real_finish(conn, alpha_id, logical_date, frame_out, settings, returns_today, *rest)

    monkeypatch.setattr(runner_mod, "_finish_one_alpha", spy)
    row = _live_row("1", "rank(returns)", settings={"pasteurize": "on"})
    summary = await run_pool(_conn_with_live_rows([row]), LOGICAL_DATE, "b1")
    assert summary.alphas_ok == 1
    frame = seen["frame"].filter((pl.col("date") == LOGICAL_DATE) & (pl.col("security_id") == "C"))
    assert frame["1.final"].to_list() == [None]
    assert seen["returns_today"]["C"] == pytest.approx(0.01)


@pytest.mark.asyncio
async def test_pool_signal_uses_previous_day_data(monkeypatch):
    _install_iceberg_stubs(monkeypatch)
    seen = {}
    real_finish = runner_mod._finish_one_alpha

    async def spy(conn, alpha_id, logical_date, frame_out, settings, returns_today, *rest):
        seen["frame"] = frame_out
        return await real_finish(conn, alpha_id, logical_date, frame_out, settings, returns_today, *rest)

    monkeypatch.setattr(runner_mod, "_finish_one_alpha", spy)
    summary = await run_pool(_conn_with_live_rows([_live_row("1", "rank(close)")]), LOGICAL_DATE, "b1")
    assert summary.alphas_ok == 1
    today = seen["frame"].filter(pl.col("date") == LOGICAL_DATE).sort("security_id")
    assert today["1.final"].to_list() == pytest.approx([0.0, 0.5, 1.0])


def test_both_paths_apply_the_data_delay():
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2] / "app"
    for rel in ("services/universe_mask.py", "pool/runner.py"):
        assert "apply_data_delay(" in (root / rel).read_text(encoding="utf-8"), rel
    assert "delay_grid_and_membership(" in (root / "services/backtest.py").read_text(encoding="utf-8")


def test_both_paths_use_the_shared_helpers():
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2] / "app"
    for rel in ("services/backtest.py", "pool/runner.py"):
        src = (root / rel).read_text(encoding="utf-8")
        assert "prepare_grid(" in src and "restrict_to_universe(" in src, rel
        assert '!= "returns"' not in src, rel


def test_both_paths_decay_the_signal_before_restricting():
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2] / "app"
    for rel, restrict_call in (("services/backtest.py", "restrict_to_universe(evaluated"),
                               ("pool/runner.py", "restrict_to_universe(frame_out")):
        src = (root / rel).read_text(encoding="utf-8")
        assert "decay_signal(" in src and restrict_call in src, rel
        assert src.index("decay_signal(") < src.index(restrict_call), rel
    portfolio = (root / "services/portfolio.py").read_text(encoding="utf-8")
    assert "ts_decay_linear" not in portfolio


@pytest.mark.asyncio
async def test_pool_execution_price_toggle_close_ignores_vwap(monkeypatch):
    _install_iceberg_stubs(monkeypatch)
    monkeypatch.setattr(runner_mod, "EXECUTION_PRICE", "close")

    captured_fields = []
    orig_load_fields = runner_mod.load_fields

    def spy_load_fields(catalog, fields, start, end, build_id=None):
        captured_fields.extend(fields)
        return orig_load_fields(catalog, fields, start, end, build_id=build_id)

    monkeypatch.setattr(runner_mod, "load_fields", spy_load_fields)

    seen = {}
    real_finish = runner_mod._finish_one_alpha

    async def spy_finish(conn, alpha_id, logical_date, frame_out, settings, returns_today, u_spec, exec_today=None):
        seen["exec_today"] = exec_today
        return await real_finish(conn, alpha_id, logical_date, frame_out, settings, returns_today, u_spec, exec_today)

    monkeypatch.setattr(runner_mod, "_finish_one_alpha", spy_finish)

    conn = _conn_with_live_alphas({"1": "rank(close)"})
    summary = await run_pool(conn, LOGICAL_DATE, "b1")

    assert summary.alphas_ok == 1
    assert "vwap" not in captured_fields
    assert seen["exec_today"] is None


@pytest.mark.asyncio
async def test_pool_vwap_missing_exec_col_fails_with_clear_error(monkeypatch):
    _install_iceberg_stubs(monkeypatch)

    def load_fields_without_vwap(catalog, fields, start, end, build_id=None):
        n = 3
        symbols = ("A", "B", "C")
        data = {
            "date": [PREV_DATE] * n + [LOGICAL_DATE] * n,
            "security_id": list(symbols) + list(symbols),
            "returns": [0.01 * (i + 1) for i in range(n)] + [0.01 * (n - i) for i in range(n)],
        }
        return pl.DataFrame(data).with_columns(
            pl.lit(1.0).alias(BASIS_PRICE_COL), pl.lit(1.0).alias(BASIS_SPLIT_COL)), None

    monkeypatch.setattr(runner_mod, "load_fields", load_fields_without_vwap)

    conn = _conn_with_live_alphas({"1": "rank(returns)"})
    summary = await run_pool(conn, LOGICAL_DATE, "b1")

    assert summary.alphas_ok == 0
    assert summary.alphas_failed == 1
    assert any("EXECUTION_PRICE = vwap nhưng thiếu cột close / vwap" in str(executed) for executed in conn.executed)


@pytest.mark.asyncio
async def test_pool_partitions_by_universe_and_masks_per_group(monkeypatch):
    _install_iceberg_stubs(monkeypatch)

    membership_columns = []
    orig_load_membership = runner_mod.load_universe_membership

    def spy_load_membership(catalog, start, end, build_id=None, columns=("in_top3000",)):
        membership_columns.append(tuple(columns))
        return orig_load_membership(catalog, start, end, build_id=build_id, columns=columns)

    monkeypatch.setattr(runner_mod, "load_universe_membership", spy_load_membership)

    restrict_mask_cols = {}
    orig_restrict = runner_mod.restrict_to_universe

    def spy_restrict(frame, membership, columns, *, mask_col):
        for col in columns:
            restrict_mask_cols[col] = mask_col
        return orig_restrict(frame, membership, columns, mask_col=mask_col)

    monkeypatch.setattr(runner_mod, "restrict_to_universe", spy_restrict)

    rows = [
        _live_row("1", "rank(close)", universe="TOP3000", settings={"pasteurize": "on"}),
        _live_row("2", "rank(volume)", universe="TOP200", settings={"pasteurize": "on"}),
    ]
    summary = await run_pool(_conn_with_live_rows(rows), LOGICAL_DATE, "b1")

    assert summary.alphas_ok == 2
    assert ("in_top3000",) in membership_columns
    assert ("in_top200",) in membership_columns
    assert restrict_mask_cols["1.final"] == "in_top3000"
    assert restrict_mask_cols["2.final"] == "in_top200"


@pytest.mark.asyncio
async def test_pool_nan_handling_wiring(monkeypatch):
    from alpha_engine.nan_handling import current_mode

    _install_iceberg_stubs(monkeypatch)

    captured_modes = {}
    orig_materialize = runner_mod.materialize_pool_frame

    def spy_materialize(artifacts, grid_lazy, build_id):
        mode = current_mode()
        for aid in artifacts:
            captured_modes[aid] = mode
        return orig_materialize(artifacts, grid_lazy, build_id)

    monkeypatch.setattr(runner_mod, "materialize_pool_frame", spy_materialize)

    rows = [
        _live_row("1", "rank(close)", universe="TOP3000", settings={"pasteurize": "on", "nan_handling": "on"}),
        _live_row("2", "rank(volume)", universe="TOP3000", settings={"pasteurize": "on", "nan_handling": "off"}),
    ]
    summary = await run_pool(_conn_with_live_rows(rows), LOGICAL_DATE, "b1")

    assert summary.alphas_ok == 2
    assert captured_modes["1"] == "on"
    assert captured_modes["2"] == "off"


