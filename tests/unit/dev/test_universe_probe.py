import datetime as dt
import polars as pl
from scripts.dev.universe_probe import (
    adv_frame,
    equal_weight_stats,
    membership,
    sp500_membership,
)


def _frame():
    days = [dt.date(2024, 1, d) for d in (2, 3, 4)] + [dt.date(2024, 2, d) for d in (1, 2)]
    rows = []
    for i, d in enumerate(days):
        late = d.month == 2
        rows += [{"date": d, "security_id": "A", "adv": 100.0, "eligible": True},
                 {"date": d, "security_id": "B", "adv": 10.0 if late else 50.0, "eligible": True},
                 {"date": d, "security_id": "C", "adv": 50.0 if late else 10.0, "eligible": True}]
    return pl.DataFrame(rows)


def test_daily_hard_cut_top2():
    m = membership(_frame(), top_n=2, exit_rank=2, rebalance="daily")
    feb1 = m.filter(pl.col("date") == dt.date(2024, 2, 1)).sort("security_id")["member"].to_list()
    assert feb1 == [True, False, True]


def test_hysteresis_keeps_b_until_rank_exceeds_exit():
    m = membership(_frame(), top_n=2, exit_rank=3, rebalance="daily")
    feb1 = m.filter(pl.col("date") == dt.date(2024, 2, 1)).sort("security_id")["member"].to_list()
    assert feb1 == [True, True, True]


def test_monthly_rebalance_only_changes_on_first_session():
    f = _frame().with_columns(
        pl.when((pl.col("date") == dt.date(2024, 1, 3)) & (pl.col("security_id") == "C")).then(999.0)
        .otherwise(pl.col("adv")).alias("adv"))
    m = membership(f, top_n=2, exit_rank=2, rebalance="monthly")
    jan3 = m.filter(pl.col("date") == dt.date(2024, 1, 3)).sort("security_id")["member"].to_list()
    assert jan3 == [True, True, False]


def test_adv_frame_cap_eligible_mega_cap_gate_g():
    days = [dt.date(2024, 1, 2), dt.date(2024, 1, 3)]
    rows = [
        {"date": days[0], "security_id": "MEGA", "raw_close": 100.0, "raw_volume": 1000.0, "cap": 3_000_000.0, "returns": 0.01},
        {"date": days[0], "security_id": "MID", "raw_close": 10.0, "raw_volume": 1000.0, "cap": 50.0, "returns": 0.01},
        {"date": days[0], "security_id": "SMALL", "raw_close": 10.0, "raw_volume": 1000.0, "cap": 40.0, "returns": 0.01},
        {"date": days[0], "security_id": "CHEAP", "raw_close": 0.5, "raw_volume": 1000.0, "cap": 100.0, "returns": 0.01},
        {"date": days[0], "security_id": "NULLCAP", "raw_close": 10.0, "raw_volume": 1000.0, "cap": None, "returns": 0.01},
        {"date": days[1], "security_id": "MEGA", "raw_close": 105.0, "raw_volume": 1000.0, "cap": 3_000_000.0, "returns": 0.05},
        {"date": days[1], "security_id": "MID", "raw_close": 10.0, "raw_volume": 1000.0, "cap": 50.0, "returns": 0.0},
        {"date": days[1], "security_id": "SMALL", "raw_close": 10.0, "raw_volume": 1000.0, "cap": 40.0, "returns": 0.0},
        {"date": days[1], "security_id": "CHEAP", "raw_close": 0.5, "raw_volume": 1000.0, "cap": 100.0, "returns": 0.0},
        {"date": days[1], "security_id": "NULLCAP", "raw_close": 10.0, "raw_volume": 1000.0, "cap": None, "returns": 0.0},
    ]
    df = pl.DataFrame(rows)
    f = adv_frame(df, window_days=2)
    day2 = f.filter(pl.col("date") == days[1]).sort("security_id")
    res_map = dict(zip(day2["security_id"].to_list(), day2["eligible"].to_list()))
    assert res_map["MEGA"] is True
    assert res_map["MID"] is True
    assert res_map["SMALL"] is False
    assert res_map["CHEAP"] is False
    assert res_map["NULLCAP"] is True


def test_adv_frame_recompute_with_different_windows_successive():
    days = [dt.date(2024, 1, d) for d in range(2, 7)]
    rows = []
    for i, d in enumerate(days):
        vol = 100.0 if i < 2 else 200.0
        rows.append({
            "date": d,
            "security_id": "A",
            "raw_close": 10.0,
            "raw_volume": vol,
            "cap": 100.0,
            "returns": 0.01,
        })
    df = pl.DataFrame(rows)
    f1 = adv_frame(df, window_days=2)
    f2 = adv_frame(f1, window_days=4)
    assert "adv" in f2.columns
    assert "eligible" in f2.columns
    last_adv = f2.filter(pl.col("date") == days[-1])["adv"].to_list()[0]
    assert last_adv == 1750.0


def test_adv_frame_preserves_independent_prev_cap_when_prev_close_exists():
    days = [dt.date(2024, 1, 2), dt.date(2024, 1, 3)]
    rows = [
        {"date": days[0], "security_id": "A", "prev_close": 10.0, "cap": 100.0, "raw_volume": 1000.0, "raw_close": 10.0, "returns": 0.01},
        {"date": days[1], "security_id": "A", "prev_close": 12.0, "cap": 120.0, "raw_volume": 1000.0, "raw_close": 12.0, "returns": 0.02},
    ]
    df = pl.DataFrame(rows)
    assert "prev_close" in df.columns
    assert "prev_cap" not in df.columns
    assert "eligible" not in df.columns

    f = adv_frame(df, window_days=2)
    assert "adv" in f.columns
    assert "eligible" in f.columns
    assert "prev_cap" in f.columns
    day2_row = f.filter(pl.col("date") == days[1])
    assert day2_row["prev_cap"].to_list()[0] == 100.0
    assert day2_row["eligible"].to_list()[0] is True


def test_equal_weight_stats_count_delay1_and_turnover():
    days = [dt.date(2024, 1, 2), dt.date(2024, 1, 3), dt.date(2024, 1, 4)]
    m_rows = [
        {"date": days[0], "security_id": "A", "member": True},
        {"date": days[0], "security_id": "B", "member": True},
        {"date": days[0], "security_id": "C", "member": False},
        {"date": days[1], "security_id": "A", "member": True},
        {"date": days[1], "security_id": "B", "member": False},
        {"date": days[1], "security_id": "C", "member": True},
        {"date": days[2], "security_id": "A", "member": True},
        {"date": days[2], "security_id": "B", "member": False},
        {"date": days[2], "security_id": "C", "member": True},
    ]
    r_rows = [
        {"date": days[0], "security_id": "A", "returns": 0.01},
        {"date": days[0], "security_id": "B", "returns": 0.02},
        {"date": days[0], "security_id": "C", "returns": 0.05},
        {"date": days[1], "security_id": "A", "returns": 0.01},
        {"date": days[1], "security_id": "B", "returns": 0.02},
        {"date": days[1], "security_id": "C", "returns": 0.05},
        {"date": days[2], "security_id": "A", "returns": 0.01},
        {"date": days[2], "security_id": "B", "returns": 0.02},
        {"date": days[2], "security_id": "C", "returns": 0.05},
    ]
    members = pl.DataFrame(m_rows)
    returns = pl.DataFrame(r_rows)
    stats = equal_weight_stats(members, returns, book_size=20_000_000.0)

    assert stats["count_by_year"][2024] == 2.0

    assert len(stats["turnover_daily"]) == 2
    assert stats["turnover_daily"][0] == ("2024-01-03", 1.0)
    assert stats["turnover_daily"][1] == ("2024-01-04", 0.0)

    assert stats["pnl_daily"][0] == ("2024-01-02", 0.0)
    assert stats["pnl_daily"][1] == ("2024-01-03", 300000.0)
    assert stats["pnl_daily"][2] == ("2024-01-04", 600000.0)


def test_sp500_membership_two_branches_assumed_since_ipo():
    sp_df = pl.DataFrame([
        {"security_id": "SP_ASSUMED", "valid_from": dt.date(2015, 1, 1), "valid_to": None, "known_from_basis": "assumed_since_ipo"},
        {"security_id": "SP_REAL", "valid_from": dt.date(2015, 1, 1), "valid_to": None, "known_from_basis": "business_date"},
    ])
    trading_days = [dt.date(2015, 6, 1), dt.date(2017, 6, 1)]
    earliest_snapshot = dt.date(2016, 9, 30)

    m_inc = sp500_membership(
        sp_df,
        trading_days=trading_days,
        include_assumed_before_snapshot=True,
        earliest_snapshot=earliest_snapshot,
    )
    d1_members = set(m_inc.filter(pl.col("date") == trading_days[0])["security_id"].to_list())
    assert d1_members == {"SP_ASSUMED", "SP_REAL"}

    m_exc = sp500_membership(
        sp_df,
        trading_days=trading_days,
        include_assumed_before_snapshot=False,
        earliest_snapshot=earliest_snapshot,
    )
    d1_exc_members = set(m_exc.filter(pl.col("date") == trading_days[0])["security_id"].to_list())
    assert d1_exc_members == {"SP_REAL"}

    d2_exc_members = set(m_exc.filter(pl.col("date") == trading_days[1])["security_id"].to_list())
    assert d2_exc_members == {"SP_ASSUMED", "SP_REAL"}
