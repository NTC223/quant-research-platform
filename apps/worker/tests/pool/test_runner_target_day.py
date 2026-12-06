import datetime as dt
import json
from pathlib import Path

import polars as pl
import pytest

from alpha_dsl import compile_alpha, load_catalog_dir
from alpha_engine import BASIS_PRICE_COL, BASIS_SPLIT_COL
from alpha_engine.entity import ENTITY_KEY
from common.publication_calendar import SessionCalendar

from app.pool import runner as runner_mod
from app.pool.runner import PoolRunSummary, run_pool

LOGICAL_DATE = dt.date(2026, 1, 15)
PREV_DATE = dt.date(2026, 1, 14)
TARGET_DATE = dt.date(2026, 1, 16)


class FakeConn:
    def __init__(self, live_rows):
        self.statements: list[str] = []
        self.executed: list[tuple] = []
        self.in_tx = False
        self._live_rows = live_rows
        self._tracking = {}
        self._targets = {}
        self._versions = {r["id"]: dict(r) for r in live_rows}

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
        self.statements.append(sql)
        self.executed.append((sql, *args))
        if "alpha_target" in sql and "INSERT" in sql:
            a_id, s_date, holdings = args[0], args[1], args[2]
            self._targets[(a_id, s_date)] = holdings
        elif "alpha_tracking" in sql and "INSERT" in sql:
            a_id, dt_val, pnl = args[0], args[1], args[2]
            self._tracking[(a_id, dt_val)] = pnl

    async def fetchval(self, sql, *args):
        self.statements.append(sql)
        self.executed.append((sql, *args))
        if "alpha_target" in sql and "COUNT" in sql:
            a_id = args[0]
            return sum(1 for (aid, _) in self._targets if aid == a_id)
        if "alpha_target" in sql and "SELECT 1" in sql:
            return 1 if self._targets else None
        if "INSERT INTO research.alpha_runs" in sql:
            return 1
        return 1

    async def fetch(self, sql, *args):
        self.statements.append(sql)
        self.executed.append((sql, *args))
        if "pool.member" in sql or (("alpha_legacy_state" in sql or "alpha_state" in sql) and ("status = 'live'" in sql or "state = 'live'" in sql)):
            return self._live_rows
        if "alpha_tracking" in sql:
            a_id = args[0]
            return [{"daily_pnl": pnl} for (aid, _), pnl in self._tracking.items() if aid == a_id]
        if "alpha_target" in sql:
            a_id, s_date = args[0], args[1]
            if (a_id, s_date) in self._targets:
                return [{"holdings": self._targets[(a_id, s_date)]}]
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


ALL_DAYS = [
    dt.date(2026, 1, 8),
    dt.date(2026, 1, 9),
    dt.date(2026, 1, 12),
    dt.date(2026, 1, 13),
    PREV_DATE,
    LOGICAL_DATE,
]


def _install_stubs(monkeypatch, symbols=("A", "B", "C"), outside=()):
    def fake_load_catalog(name):
        return "fake-catalog"

    def fake_load_trading_days(catalog, win_start, end_date):
        return [d for d in ALL_DAYS if d <= end_date]

    def fake_load_fields(catalog, fields, start, end, build_id=None):
        days_in = [d for d in ALL_DAYS if start <= d <= end]
        n_days = len(days_in)
        n = len(symbols)
        dates_list = []
        sec_list = []
        for d in days_in:
            for s in symbols:
                dates_list.append(d)
                sec_list.append(s)
        data = {
            "date": dates_list,
            "security_id": sec_list,
        }
        for f in fields:
            if f == "vendor_sector":
                data[f] = ["Tech", "Finance", "Tech"] * n_days
            elif f in ("vendor_industry", "fama_industry"):
                data[f] = ["Software", "Banking", "Hardware"] * n_days
            elif f == "returns":
                data[f] = [0.01 * (i + 1) for i in range(n)] * n_days
            else:
                data[f] = [10.0 + i for i in range(n)] * n_days
        return (
            pl.DataFrame(data).with_columns(
                pl.lit(1.0).alias(BASIS_PRICE_COL),
                pl.lit(1.0).alias(BASIS_SPLIT_COL),
            ),
            None,
        )

    def fake_load_universe_membership(catalog, start, end, build_id=None, columns=("in_top3000",)):
        days_in = [d for d in ALL_DAYS if start <= d <= end]
        n_days = len(days_in)
        n = len(symbols)
        dates_list = []
        sec_list = []
        for d in days_in:
            for s in symbols:
                dates_list.append(d)
                sec_list.append(s)
        data = {
            "date": dates_list,
            "security_id": sec_list,
        }
        for col in columns:
            data[col] = [s not in outside for s in symbols] * n_days
        return pl.DataFrame(data)


    monkeypatch.setattr(runner_mod, "load_catalog", fake_load_catalog)
    monkeypatch.setattr(runner_mod, "load_trading_days", fake_load_trading_days)
    monkeypatch.setattr(runner_mod, "load_fields", fake_load_fields)
    monkeypatch.setattr(runner_mod, "load_universe_membership", fake_load_universe_membership)


@pytest.mark.asyncio
async def test_target_row_uses_data_through_d(monkeypatch):
    _install_stubs(monkeypatch)
    seen_target_holdings = {}

    real_finish = runner_mod._finish_one_alpha

    async def spy(conn, alpha_id, logical_date, frame_out, settings, returns_today, *rest, **kwargs):
        res = await real_finish(conn, alpha_id, logical_date, frame_out, settings, returns_today, *rest, **kwargs)
        target_rows = frame_out.filter(pl.col("date") == TARGET_DATE).sort(ENTITY_KEY)
        assert len(target_rows) == 3
        assert target_rows["1.final"].null_count() == 0
        return res

    monkeypatch.setattr(runner_mod, "_finish_one_alpha", spy)
    conn = FakeConn([_live_row("1", "rank(close)")])
    summary = await run_pool(conn, LOGICAL_DATE, "b1")
    assert summary.alphas_ok == 1


@pytest.mark.asyncio
async def test_target_row_not_wiped_by_universe_mask(monkeypatch):
    _install_stubs(monkeypatch, outside=("C",))

    real_finish = runner_mod._finish_one_alpha

    async def spy(conn, alpha_id, logical_date, frame_out, settings, returns_today, *rest, **kwargs):
        target_rows = frame_out.filter(pl.col("date") == TARGET_DATE).sort(ENTITY_KEY)
        row_a = target_rows.filter(pl.col(ENTITY_KEY) == "A")
        row_c = target_rows.filter(pl.col(ENTITY_KEY) == "C")
        assert row_a["1.final"].to_list()[0] is not None
        assert row_c["1.final"].to_list()[0] is None
        return await real_finish(conn, alpha_id, logical_date, frame_out, settings, returns_today, *rest, **kwargs)

    monkeypatch.setattr(runner_mod, "_finish_one_alpha", spy)
    conn = FakeConn([_live_row("1", "rank(close)", settings={"pasteurize": "on"})])
    summary = await run_pool(conn, LOGICAL_DATE, "b1")
    assert summary.alphas_ok == 1


@pytest.mark.asyncio
async def test_pool_matches_simulate_path(monkeypatch):
    from app.services.settings_validation import validate_settings
    from app.services.universe_mask import apply_data_delay, decay_signal, neutralize_before_decay, restrict_to_universe, prepare_grid
    from app.services.portfolio import build_weights
    from alpha_engine.grid import build_grid
    from alpha_engine.polars_evaluator import evaluate_artifact

    _install_stubs(monkeypatch)
    row = _live_row(
        "1", "rank(close)",
        settings={"neutralization": "sector", "decay": 3, "pasteurize": "off"}
    )
    conn = FakeConn([row])
    summary = await run_pool(conn, LOGICAL_DATE, "b1")
    assert summary.alphas_ok == 1

    assert (1, TARGET_DATE) in conn._targets

    symbols = ("A", "B", "C")
    n = len(symbols)
    days_in = ALL_DAYS[1:]
    trading_days = days_in + [TARGET_DATE]
    n_days = len(days_in)
    dates_list = []
    sec_list = []
    for d in days_in:
        for s in symbols:
            dates_list.append(d)
            sec_list.append(s)
    data = {
        "date": dates_list,
        "security_id": sec_list,
        "vendor_sector": ["Tech", "Finance", "Tech"] * n_days,
        "vendor_industry": ["Software", "Banking", "Hardware"] * n_days,
        "fama_industry": ["Software", "Banking", "Hardware"] * n_days,
        "returns": [0.01 * (i + 1) for i in range(n)] * n_days,
        "close": [10.0 + i for i in range(n)] * n_days,
    }
    field_frame = pl.DataFrame(data).with_columns(
        pl.lit(1.0).alias(BASIS_PRICE_COL),
        pl.lit(1.0).alias(BASIS_SPLIT_COL),
    )
    grid = build_grid(trading_days, list(symbols), field_frame)
    memb_df = pl.DataFrame({
        "date": dates_list,
        "security_id": sec_list,
        "in_top3000": [True] * (n_days * n),
    })
    grid = prepare_grid(grid, memb_df, ["close", "returns", "vendor_sector", "vendor_industry", "fama_industry"], False, mask_col="in_top3000")
    from alpha_engine.polars_ops.cross_sectional import UNIVERSE_MASK_COLUMN
    grid = apply_data_delay(grid, ["close", "returns", "vendor_sector", "vendor_industry", "fama_industry", BASIS_PRICE_COL, BASIS_SPLIT_COL, UNIVERSE_MASK_COLUMN], 1)

    settings = validate_settings({"neutralization": "sector", "decay": 3, "pasteurize": "off"})
    group_col = "vendor_sector"
    evaluated = evaluate_artifact(row["code"]["artifact"], grid)
    output_col = next(iter(row["code"]["artifact"]["dag"]["outputs"].values()))
    evaluated = evaluated.rename({output_col: "signal"})
    memb_shifted = grid.select(["date", ENTITY_KEY, pl.col("in_universe").alias("in_top3000")])
    if settings.decay > 1:
        evaluated = neutralize_before_decay(
            evaluated, memb_shifted, ["signal"], mask_col="in_top3000",
            neutralization="sector", group_col=group_col,
        )
    evaluated = decay_signal(evaluated, ["signal"], settings.decay)
    evaluated = restrict_to_universe(evaluated, memb_shifted, ["signal"], mask_col="in_top3000")
    sim_weights_df = build_weights(evaluated, settings, group_col=group_col)

    sim_target_row = sim_weights_df.filter(pl.col("date") == TARGET_DATE).sort(ENTITY_KEY)
    sim_target_weights = dict(zip(sim_target_row[ENTITY_KEY].to_list(), sim_target_row["w"].to_list()))

    raw_pool_target = conn._targets[(1, TARGET_DATE)]
    pool_target_weights = json.loads(raw_pool_target) if isinstance(raw_pool_target, str) else dict(raw_pool_target)
    assert pool_target_weights == pytest.approx(sim_target_weights)


@pytest.mark.asyncio
async def test_first_night_fallback(monkeypatch):
    _install_stubs(monkeypatch)
    conn = FakeConn([_live_row("1", "rank(close)"), _live_row("2", "rank(close)")])
    assert len(conn._targets) == 0

    summary = await run_pool(conn, LOGICAL_DATE, "b1")
    assert summary.alphas_ok == 2
    assert (1, LOGICAL_DATE) in conn._tracking
    assert conn._tracking[(1, LOGICAL_DATE)] == 0.0
    assert (2, LOGICAL_DATE) in conn._tracking
    assert conn._tracking[(2, LOGICAL_DATE)] == 0.0
    assert (1, TARGET_DATE) in conn._targets
    assert (2, TARGET_DATE) in conn._targets


def test_pool_frame_preserves_fama_industry_instead_of_vendor_industry():
    from app.pool.frame import materialize_pool_frame

    catalog = load_catalog_dir(Path(__file__).resolve().parents[4] / "configs" / "fields")
    artifacts = {"1": compile_alpha("rank(close)", "1", field_catalog=catalog).to_dict()}
    tall = pl.LazyFrame({
        "date": ["2026-01-01"],
        "security_id": ["SEC1"],
        "close": [10.0],
        "vendor_sector": ["Tech"],
        "vendor_industry": ["Software"],
        "fama_industry": ["Computers"],
        BASIS_PRICE_COL: [1.0],
        BASIS_SPLIT_COL: [1.0],
    })
    res = materialize_pool_frame(artifacts, tall, build_id="b1")
    assert "vendor_sector" in res.frame.columns
    assert "fama_industry" in res.frame.columns
    assert "vendor_industry" not in res.frame.columns
