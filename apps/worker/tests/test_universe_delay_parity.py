from __future__ import annotations

import datetime as dt

import polars as pl
import pytest

from alpha_engine import BASIS_PRICE_COL, BASIS_SPLIT_COL
from alpha_engine.entity import ENTITY_KEY
from app.pool.night import delay_night_grid
from app.services.universe_mask import delay_grid_and_membership, prepare_grid, restrict_to_universe

MASK = "in_top3000"
DAYS = [dt.date(2026, 10, 1) + dt.timedelta(days=i) for i in range(8)]
FLAGS = {
    "A": [False, False, False, True, True, True, True, True],
    "B": [True, True, True, True, False, False, False, False],
    "C": [True] * 8,
    "D": [True, True, None, True, True, True, True, True],
}


def _frames() -> tuple[pl.DataFrame, pl.DataFrame]:
    rows, memb = [], []
    for sec, flags in FLAGS.items():
        for i, d in enumerate(DAYS):
            rows.append({"date": d, ENTITY_KEY: sec, "close": 10.0 + i, "vwap": 10.0 + i, "returns": 0.01 * (i + 1),
                         BASIS_PRICE_COL: 1.0, BASIS_SPLIT_COL: 1.0})
            if flags[i] is not None:
                memb.append({"date": d, ENTITY_KEY: sec, MASK: flags[i], "in_sub": flags[i] and sec != "C"})
    return pl.DataFrame(rows).sort([ENTITY_KEY, "date"]), pl.DataFrame(memb)


def _positions(grid: pl.DataFrame, membership: pl.DataFrame) -> pl.DataFrame:
    sig = grid.select("date", ENTITY_KEY, pl.col("close").alias("signal"))
    out = restrict_to_universe(sig, membership, ["signal"], mask_col=MASK)
    return out.sort([ENTITY_KEY, "date"])


@pytest.mark.parametrize("pasteurize_on", [True, False])
@pytest.mark.parametrize("delay", [1, 2])
def test_simulate_and_pool_restrict_the_same_cells(pasteurize_on: bool, delay: int) -> None:
    grid0, memb = _frames()
    grid = prepare_grid(grid0, memb, ["close"], pasteurize_on, mask_col=MASK)

    sim_grid, sim_memb = delay_grid_and_membership(
        grid, memb, ["close", BASIS_PRICE_COL, BASIS_SPLIT_COL], [MASK, "in_sub"], delay)
    pool_grid, pool_memb = delay_night_grid(grid, ["close"], delay, MASK)

    assert sim_grid.sort([ENTITY_KEY, "date"]).select(pool_grid.columns).equals(pool_grid.sort([ENTITY_KEY, "date"]))
    assert _positions(sim_grid, sim_memb).equals(_positions(pool_grid, pool_memb))


def test_entry_and_exit_follow_the_delayed_flag() -> None:
    grid0, memb = _frames()
    grid = prepare_grid(grid0, memb, ["close"], False, mask_col=MASK)
    g, m = delay_grid_and_membership(grid, memb, ["close"], [MASK, "in_sub"], 1)
    pos = _positions(g.with_columns(close=pl.lit(1.0)), m)

    def at(sec: str, i: int):
        return pos.filter((pl.col(ENTITY_KEY) == sec) & (pl.col("date") == DAYS[i]))["signal"].item()

    assert at("A", 3) is None and at("A", 4) == 1.0
    assert at("B", 4) == 1.0 and at("B", 5) is None
    assert at("D", 3) is None and at("D", 4) == 1.0
    sub = m.filter(pl.col(ENTITY_KEY) == "A").sort("date")["in_sub"].to_list()
    assert sub[:4] == [None, False, False, False] and sub[4] is True
