from __future__ import annotations

import csv
import pathlib
import shlex
import subprocess
import sys

import pytest

_UNIVERSE_VARS_JSON = subprocess.run(
    [sys.executable, "-m", "pipelines.modeling.universe_vars"],
    capture_output=True,
    text=True,
    check=True,
).stdout.strip()

SEED_DIR = pathlib.Path(__file__).parents[2] / "analytics" / "dbt" / "seeds" / "curated_pit"
T = "lakehouse.curated_pit_test"


def _security_ids() -> dict[str, str]:
    with (SEED_DIR / "pit_seed_security.csv").open(newline="", encoding="utf-8") as handle:
        return {row["symbol"]: row["security_id"] for row in csv.DictReader(handle)}


SID = _security_ids()


def _run_dbt(command: str) -> None:
    parts = []
    for part in command.split("&&"):
        p = part.strip()
        if ("dbt seed" in p or "dbt build" in p or "dbt run" in p) and "--vars" not in p:
            p = f"{p} --vars {shlex.quote(_UNIVERSE_VARS_JSON)}"
        parts.append(p)
    full_command = " && ".join(parts)
    cmd = [
        "docker", "compose", "--env-file", ".env",
        "-f", "infra/docker-compose.yml", "run", "--rm", "--no-deps",
        "--entrypoint", "sh", "dbt", "-c", full_command,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(
            f"dbt command '{full_command}' failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )


def _query_trino(sql: str) -> list[list[str | None]]:
    cmd = [
        "docker", "compose", "--env-file", ".env",
        "-f", "infra/docker-compose.yml", "exec", "-T", "trino",
        "trino", "--output-format", "TSV", "--execute", sql,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    rows = []
    for line in res.stdout.splitlines():
        parts = line.split("\t")
        rows.append([p if p != "NULL" and p != "" else None for p in parts])
    return rows


def _cell(row: list[str | None], idx: int) -> str | None:
    if idx < len(row):
        val = row[idx]
        return val if val != "NULL" and val != "" else None
    return None


def _num(row: list[str | None], idx: int) -> float:
    value = _cell(row, idx)
    assert value is not None, f"cột {idx} null: {row}"
    return float(value)


@pytest.fixture(scope="module", autouse=True)
def setup_curated_pit_fixtures():
    _run_dbt("dbt seed --select path:seeds/curated_pit && dbt build --select path:models/curated_pit_test")


def test_fixture_price_adj_factors_and_close():
    rows = _query_trino(
        f"select date, adj_factor, close from {T}.__pit_test_price "
        f"where security_id = '{SID['PRC']}' order by date;"
    )
    assert [_cell(r, 0) for r in rows] == ["2024-01-02", "2024-01-03", "2024-01-04"]
    assert _num(rows[0], 1) == pytest.approx(16.0 / 33.0, rel=1e-6)
    assert _num(rows[0], 2) == pytest.approx(800.0 / 33.0, rel=1e-6)
    assert _num(rows[1], 1) == pytest.approx(32.0 / 33.0, rel=1e-6)
    assert _num(rows[1], 2) == pytest.approx(960.0 / 33.0, rel=1e-6)
    assert _num(rows[2], 1) == pytest.approx(1.0, rel=1e-6)
    assert _num(rows[2], 2) == pytest.approx(32.0, rel=1e-6)


def test_fixture_price_returns_are_total_returns():
    rows = _query_trino(
        f"select date, returns from {T}.__pit_test_price "
        f"where security_id = '{SID['PRC']}' order by date;"
    )
    assert len(rows) == 3
    assert _cell(rows[0], 1) is None
    assert _num(rows[1], 1) == pytest.approx(0.2, abs=1e-6)
    assert _num(rows[2], 1) == pytest.approx(0.1, abs=1e-6)


def test_fixture_price_typical_price():
    rows = _query_trino(
        f"select date, typical_price_asof from {T}.__pit_test_price "
        f"where security_id = '{SID['PRC']}' order by date;"
    )
    assert len(rows) == 3
    assert _num(rows[0], 1) == pytest.approx(50.0, rel=1e-9)


def test_fixture_price_split_basis_and_volume():
    rows = _query_trino(
        f"select date, split_adj_factor from {T}.__pit_test_price "
        f"where security_id = '{SID['PRC']}' order by date;"
    )
    assert [_num(r, 1) for r in rows] == pytest.approx([0.5, 1.0, 1.0], rel=1e-9)


def test_fixture_price_spinoff_keeps_returns_continuous():
    rows = _query_trino(
        f"select date, returns, close, total_distribution, split_adj_factor from {T}.__pit_test_price "
        f"where security_id = '{SID['SPN']}' order by date;"
    )
    assert [_cell(r, 0) for r in rows] == ["2024-02-01", "2024-02-02", "2024-02-05", "2024-02-06"]
    assert _cell(rows[0], 1) is None
    assert _num(rows[1], 1) == pytest.approx(0.0, abs=1e-9)
    assert _num(rows[2], 1) == pytest.approx(0.025, abs=1e-9)
    assert _num(rows[3], 1) == pytest.approx(0.0, abs=1e-9)
    assert [_num(r, 2) for r in rows] == pytest.approx([40.0, 40.0, 41.0, 41.0], rel=1e-9)
    assert _num(rows[1], 3) == pytest.approx(20.0, rel=1e-9)
    assert [_num(r, 4) for r in rows] == pytest.approx([0.5, 0.5, 0.5, 1.0], rel=1e-9)


def test_fixture_price_dividend_field_excludes_spinoff():
    rows = _query_trino(
        f"select dividend, split from {T}.__pit_test_price "
        f"where security_id = '{SID['SPN']}' order by date;"
    )
    assert [_cell(r, 0) for r in rows] == [None, None, None, None]
    assert _cell(rows[2], 1) is None
    assert _num(rows[3], 1) == pytest.approx(2.0, rel=1e-9)


def test_fixture_price_snaps_event_to_next_trading_day():
    rows = _query_trino(
        f"select date, adj_factor, returns from {T}.__pit_test_price "
        f"where security_id = '{SID['SNP']}' order by date;"
    )
    assert len(rows) == 3
    assert _num(rows[0], 1) == pytest.approx(99.0 / 99.75, rel=1e-9)
    assert _num(rows[1], 1) == pytest.approx(1.0, rel=1e-9)
    assert _num(rows[1], 2) == pytest.approx(-0.0025, abs=1e-9)


def test_fixture_price_does_not_snap_beyond_seven_days():
    rows = _query_trino(
        f"select date, adj_factor from {T}.__pit_test_price "
        f"where security_id = '{SID['FAR']}' order by date;"
    )
    assert len(rows) == 2
    assert _num(rows[0], 1) == pytest.approx(1.0, rel=1e-9)
    assert _num(rows[1], 1) == pytest.approx(1.0, rel=1e-9)


def test_fixture_price_has_no_duplicate_bars():
    rows = _query_trino(
        f"select count(*), count(distinct (security_id, date)) from {T}.__pit_test_price;"
    )
    assert int(_num(rows[0], 0)) == int(_num(rows[0], 1)) == 12


def test_fixture_price_split_and_dividend_are_null_off_event_days():
    rows = _query_trino(
        f"select date, split, dividend from {T}.__pit_test_price "
        f"where security_id = '{SID['PRC']}' order by date;"
    )
    assert _cell(rows[0], 1) is None and _cell(rows[0], 2) is None
    assert _num(rows[1], 1) == pytest.approx(2.0, rel=1e-9)
    assert _cell(rows[1], 2) is None
    assert _cell(rows[2], 1) is None
    assert _num(rows[2], 2) == pytest.approx(1.0, rel=1e-9)

    rows = _query_trino(
        f"select dividend from {T}.__pit_test_price "
        f"where security_id = '{SID['SNP']}' and date = date '2024-01-15';"
    )
    assert len(rows) == 1
    assert _num(rows[0], 0) == pytest.approx(0.75, rel=1e-9)


def test_fixture_universe_adv_trading_gap():
    rows = _query_trino(
        f"select adv_63 from {T}.__pit_test_universe "
        f"where security_id = '{SID['GAP']}' and date = date '2024-01-09';"
    )
    assert len(rows) == 1
    assert _num(rows[0], 0) == pytest.approx(600.0, rel=1e-9)


def test_fixture_universe_ranking_and_tiebreak():
    rows = _query_trino(
        f"select security_id, dollar_volume_rank, in_top3000 from {T}.__pit_test_universe "
        "where date = date '2024-01-11' order by dollar_volume_rank;"
    )
    assert [(_cell(r, 0), int(_num(r, 1)), _cell(r, 2)) for r in rows] == [
        (SID["TIE_A"], 1, "true"),
        (SID["TIE_B"], 2, "true"),
        (SID["TIE_C"], 3, "true"),
        (SID["TIE_D"], 4, "false"),
        (SID["GAP"], 5, "false"),
    ]


def test_fixture_universe_excludes_non_candidates():
    for sym in ("NOC", "CLSX"):
        rows = _query_trino(
            f"select count(*) from {T}.__pit_test_universe where security_id = '{SID[sym]}';"
        )
        assert int(_num(rows[0], 0)) == 0, f"{sym} không được có dòng trong universe"


def test_fixture_universe_has_no_rows_after_the_last_price_date():
    rows = _query_trino(
        f"select count(*), cast(max(date) as varchar) from {T}.__pit_test_universe "
        f"where security_id = '{SID['DEL']}';"
    )
    assert int(_num(rows[0], 0)) == 3
    assert _cell(rows[0], 1) == "2024-01-04"


def test_fixture_group_resolves_exchange_by_security_and_sector_by_company():
    rows = _query_trino(
        f"select cast(date as varchar), security_id, exchange, vendor_sector, vendor_industry, country, market, "
        f"cast(known_from as varchar), fama_industry from {T}.__pit_test_group order by date, security_id;"
    )
    internet = "Internet Content & Information"
    assert rows == [
        ["2024-03-01", SID["GRPA"], "NASDAQ", "Technology", "Software", "US", "US", "2024-01-01", "Software"],
        ["2024-03-01", SID["GRPB"], "NYSE", "Technology", "Software", "US", "US", "2024-01-01", "Software"],
        ["2024-08-01", SID["GRPA"], "NYSE", "Communication Services", internet, "US", "US", "2024-07-01", "Communication"],
        ["2024-08-01", SID["GRPB"], "NYSE", "Communication Services", internet, "US", "US", "2024-07-01", "Communication"],
    ]


def test_fixture_period_select_two_tier():
    rows = _query_trino(
        f"select cast(date as varchar), cast(period_end_date as varchar), metric_value "
        f"from {T}.__pit_test_period_select where security_id = '{SID['TIER']}' order by date;"
    )
    assert len(rows) == 2
    assert rows[0][:2] == ["2024-05-01", "2024-03-31"]
    assert _num(rows[0], 2) == pytest.approx(100.0, rel=1e-9)
    assert rows[1][:2] == ["2024-08-10", "2024-06-30"]
    assert _num(rows[1], 2) == pytest.approx(200.0, rel=1e-9)


def test_fixture_staleness():
    rows = _query_trino(
        f"select cast(date as varchar), metric_value from {T}.__pit_test_staleness "
        f"where security_id = '{SID['STALE']}' order by date;"
    )
    assert len(rows) == 2
    assert _cell(rows[0], 0) == "2024-06-01"
    assert _num(rows[0], 1) == pytest.approx(500.0, rel=1e-9)
    assert _cell(rows[1], 0) == "2024-09-01"
    assert _cell(rows[1], 1) is None


def test_fixture_statement_drops_annual_rows():
    rows = _query_trino(f"select count(*) from {T}.__pit_test_statement where period = 'FY';")
    assert int(_num(rows[0], 0)) == 0
    rows = _query_trino(
        f"select revenue from {T}.__pit_test_statement "
        f"where security_id = '{SID['TTM']}' and period_end_date = date '2024-12-31';"
    )
    assert len(rows) == 1
    assert _num(rows[0], 0) == 400.0


def test_fixture_statement_restatement_of_one_statement_carries_the_other_two():
    rows = _query_trino(
        f"select cast(known_from as varchar), revenue, total_assets, operating_cash_flow "
        f"from {T}.__pit_test_statement "
        f"where security_id = '{SID['RSTX']}' and period_end_date = date '2024-03-31' order by known_from;"
    )
    assert [_cell(r, 0) for r in rows] == ["2024-05-01", "2025-06-01"]
    assert [_num(r, 1) for r in rows] == [100.0, 900.0]
    assert [_num(r, 2) for r in rows] == [100.0, 100.0]
    assert [_num(r, 3) for r in rows] == [3.0, 3.0]


def test_fixture_statement_two_classes_each_get_own_report():
    rows = _query_trino(
        f"select security_id, revenue from {T}.__pit_test_statement "
        f"where cik = 'CCLS' order by security_id;"
    )
    assert [_cell(r, 0) for r in rows] == [SID["CLSA"], SID["CLSB"], SID["CLSX"]]
    assert [_num(r, 1) for r in rows] == [700.0, 999.0, 700.0]


def test_fixture_statement_multiple_reporting_securities_same_cik():
    row_tday = _query_trino(
        f"select revenue from {T}.__pit_test_statement "
        f"where security_id = '{SID['TDAY']}' and period_end_date = date '2024-03-31';"
    )
    assert len(row_tday) == 1
    assert _num(row_tday[0], 0) == pytest.approx(900.0, rel=1e-9)

    row_newm = _query_trino(
        f"select revenue from {T}.__pit_test_statement "
        f"where security_id = '{SID['NEWM']}' and period_end_date = date '2024-03-31' "
        f"and known_from = date '2024-06-01';"
    )
    assert len(row_newm) == 1
    assert _num(row_newm[0], 0) == pytest.approx(400.0, rel=1e-9)


def test_fixture_statement_sibling_later_known_from_does_not_leak_into_own_report():
    rows_tday = _query_trino(
        f"select cast(known_from as varchar), revenue from {T}.__pit_test_statement "
        f"where security_id = '{SID['TDAY']}' and period_end_date = date '2024-03-31' "
        f"order by known_from;"
    )
    assert len(rows_tday) == 1
    assert [_cell(rows_tday[0], 0), _num(rows_tday[0], 1)] == ["2024-05-01", 900.0]

    rows_newm = _query_trino(
        f"select cast(known_from as varchar), revenue from {T}.__pit_test_statement "
        f"where security_id = '{SID['NEWM']}' and period_end_date = date '2024-03-31' "
        f"order by known_from;"
    )
    assert len(rows_newm) == 2
    assert [_cell(rows_newm[0], 0), _num(rows_newm[0], 1)] == ["2024-05-01", 900.0]
    assert [_cell(rows_newm[1], 0), _num(rows_newm[1], 1)] == ["2024-06-01", 400.0]


def test_fixture_statement_sibling_inherits_report_when_no_own_report():
    rows = _query_trino(
        f"select security_id, revenue from {T}.__pit_test_statement "
        f"where cik = 'CBRK' order by security_id;"
    )
    assert len(rows) == 2
    assert [_cell(r, 0) for r in rows] == [SID["BRKB"], SID["BRKA"]]
    assert [_num(r, 1) for r in rows] == [500.0, 500.0]


def test_fixture_statement_sibling_inherits_before_first_own_filing_and_drops_later_sibling_filings():
    rows_seqb_p1 = _query_trino(
        f"select cast(known_from as varchar), revenue from {T}.__pit_test_statement "
        f"where security_id = '{SID['SEQB']}' and period_end_date = date '2023-12-31' "
        f"order by known_from;"
    )
    assert len(rows_seqb_p1) == 1
    assert [_cell(rows_seqb_p1[0], 0), _num(rows_seqb_p1[0], 1)] == ["2024-02-01", 100.0]


def test_fixture_statement_puts_per_share_values_on_one_split_basis():
    rows = _query_trino(
        f"select cast(period_end_date as varchar), eps_diluted_adj, shares_diluted_adj, eps_basic_adj, shares_basic_adj "
        f"from {T}.__pit_test_statement where security_id = '{SID['SPLT']}' order by period_end_date;"
    )
    assert len(rows) == 5
    for row in rows:
        assert _num(row, 1) == pytest.approx(0.05, rel=1e-9), row
        assert _num(row, 2) == pytest.approx(400.0, rel=1e-9), row
        assert _num(row, 3) == pytest.approx(0.05, rel=1e-9), row
        assert _num(row, 4) == pytest.approx(400.0, rel=1e-9), row


def test_fixture_share_count_is_anchored_at_the_filing_date():
    rows = _query_trino(
        f"select shares_outstanding_adj from {T}.__pit_test_share_count "
        f"where security_id = '{SID['SPLT']}' order by filing_date;"
    )
    assert [_num(r, 0) for r in rows] == pytest.approx([400.0, 400.0], rel=1e-9)
    rows = _query_trino(
        f"select security_id, shares_outstanding_adj from {T}.__pit_test_share_count "
        f"where cik = 'CCLS' order by security_id;"
    )
    assert [_cell(r, 0) for r in rows] == [SID["CLSA"], SID["CLSB"], SID["CLSX"]]
    assert [_num(r, 1) for r in rows] == [5000.0, 5000.0, 5000.0]


def test_fixture_share_count_sibling_security_share_factor():
    row_rep = _query_trino(
        f"select share_factor, shares_outstanding_adj from {T}.__pit_test_share_count "
        f"where security_id = '{SID['BRKB']}';"
    )
    assert len(row_rep) == 1
    assert _num(row_rep[0], 0) == pytest.approx(1.52, rel=1e-9)

    row_sib = _query_trino(
        f"select share_factor, shares_outstanding_adj from {T}.__pit_test_share_count "
        f"where security_id = '{SID['BRKA']}';"
    )
    assert len(row_sib) == 1
    assert _cell(row_sib[0], 0) is None, f"nhận {row_sib[0][0]}"
    assert _num(row_sib[0], 1) == pytest.approx(1000.0, rel=1e-9)

    row_ccls = _query_trino(
        f"select share_factor, shares_outstanding_adj from {T}.__pit_test_share_count "
        f"where security_id = '{SID['CLSB']}';"
    )
    assert len(row_ccls) == 1
    assert _num(row_ccls[0], 0) == pytest.approx(1.0, rel=1e-9)


def test_fixture_share_count_two_classes_each_get_own_share_count():
    rows = _query_trino(
        f"select security_id, shares_outstanding_adj from {T}.__pit_test_share_count "
        f"where cik = 'CSEQ' and observation_date = date '2024-04-20' order by security_id;"
    )
    assert [_cell(r, 0) for r in rows] == [SID["SEQA"], SID["SEQB"]]
    assert [_num(r, 1) for r in rows] == [2000.0, 2500.0]


def test_fixture_share_count_multiple_reporting_securities_same_cik():
    row_tday = _query_trino(
        f"select share_factor, shares_outstanding_adj from {T}.__pit_test_share_count "
        f"where security_id = '{SID['TDAY']}';"
    )
    assert len(row_tday) == 1
    assert _num(row_tday[0], 0) == pytest.approx(2.0, rel=1e-9)
    assert _num(row_tday[0], 1) == pytest.approx(700.0, rel=1e-9)

    row_newm = _query_trino(
        f"select share_factor, shares_outstanding_adj from {T}.__pit_test_share_count "
        f"where security_id = '{SID['NEWM']}' and known_from = date '2024-06-01';"
    )
    assert len(row_newm) == 1
    assert _num(row_newm[0], 0) == pytest.approx(1.0, rel=1e-9)
    assert _num(row_newm[0], 1) == pytest.approx(300.0, rel=1e-9)


def test_fixture_share_count_sibling_later_known_from_does_not_leak_into_own_share_count():
    rows_tday = _query_trino(
        f"select cast(known_from as varchar), share_factor, shares_outstanding_adj "
        f"from {T}.__pit_test_share_count "
        f"where security_id = '{SID['TDAY']}' and observation_date = date '2024-04-20' "
        f"order by known_from;"
    )
    assert len(rows_tday) == 1
    assert [_cell(rows_tday[0], 0), _num(rows_tday[0], 1), _num(rows_tday[0], 2)] == ["2024-05-01", 2.0, 700.0]

    rows_newm = _query_trino(
        f"select cast(known_from as varchar), share_factor, shares_outstanding_adj "
        f"from {T}.__pit_test_share_count "
        f"where security_id = '{SID['NEWM']}' and observation_date = date '2024-04-20' "
        f"order by known_from;"
    )
    assert len(rows_newm) == 2
    assert [_cell(rows_newm[0], 0), _cell(rows_newm[0], 1), _num(rows_newm[0], 2)] == ["2024-05-01", None, 700.0]
    assert [_cell(rows_newm[1], 0), _num(rows_newm[1], 1), _num(rows_newm[1], 2)] == ["2024-06-01", 1.0, 300.0]


def test_fixture_share_count_sibling_inherits_before_first_own_filing_and_drops_later_sibling_filings():
    rows_seqb_p1 = _query_trino(
        f"select cast(known_from as varchar), shares_outstanding_adj "
        f"from {T}.__pit_test_share_count "
        f"where security_id = '{SID['SEQB']}' and observation_date = date '2024-01-20' "
        f"order by known_from;"
    )
    assert len(rows_seqb_p1) == 1
    assert [_cell(rows_seqb_p1[0], 0), _num(rows_seqb_p1[0], 1)] == ["2024-02-01", 1000.0]


def test_fixture_fundamental_daily_per_share_values_follow_the_split_basis_of_the_date():
    rows = _query_trino(
        f"select cast(date as varchar), eps_diluted, eps_basic, shares_diluted, shares_basic, shares_outstanding, "
        f"cast(statement_period_end_date as varchar) from {T}.__pit_test_fundamental_daily "
        f"where security_id = '{SID['SPLT']}' order by date;"
    )
    assert [_cell(r, 0) for r in rows] == ["2024-08-10", "2024-08-20"]
    assert [_cell(r, 6) for r in rows] == ["2024-06-30", "2024-06-30"]
    before, after = rows
    assert [_num(before, i) for i in (1, 2, 3, 4, 5)] == pytest.approx([0.2, 0.2, 100.0, 100.0, 100.0], rel=1e-9)
    assert [_num(after, i) for i in (1, 2, 3, 4, 5)] == pytest.approx([0.05, 0.05, 400.0, 400.0, 400.0], rel=1e-9)


def test_fixture_fundamental_daily_free_cash_flow_follows_the_sign_of_net_capex():
    rows = _query_trino(
        f"select free_cash_flow, capex, cfo from {T}.__pit_test_fundamental_daily "
        f"where security_id = '{SID['SPLT']}' and date = date '2024-08-10';"
    )
    assert [_num(rows[0], i) for i in (0, 1, 2)] == [5.0, 2.0, 3.0]


def test_fixture_fundamental_daily_cash_equivalents_survive_a_null_investment_line():
    rows = _query_trino(
        f"select cash_equivalents from {T}.__pit_test_fundamental_daily "
        f"where security_id = '{SID['SPLT']}' and date = date '2024-08-10';"
    )
    assert _num(rows[0], 0) == 10.0


def test_fixture_fundamental_daily_two_classes_read_own_report_and_inherited_share_count():
    rows = _query_trino(
        f"select security_id, revenue, shares_outstanding from {T}.__pit_test_fundamental_daily "
        f"where date = date '2024-05-10' order by security_id;"
    )
    assert [_cell(r, 0) for r in rows] == [SID["CLSA"], SID["CLSB"]]
    assert [_num(r, 1) for r in rows] == [700.0, 999.0]
    assert [_num(r, 2) for r in rows] == [5000.0, 5000.0]

    rows_excluded = _query_trino(
        f"select count(*) from {T}.__pit_test_fundamental_daily "
        f"where security_id in ('{SID['CLSX']}', '{SID['NOC']}');"
    )
    assert int(_num(rows_excluded[0], 0)) == 0


def test_fixture_fundamental_daily_sibling_later_known_from_does_not_override_own_report_in_spine():
    rows = _query_trino(
        f"select security_id, revenue, shares_outstanding, share_factor "
        f"from {T}.__pit_test_fundamental_daily "
        f"where security_id = '{SID['TDAY']}' and date = date '2024-06-15';"
    )
    assert len(rows) == 1
    assert [_cell(rows[0], 0), _num(rows[0], 1), _num(rows[0], 2), _num(rows[0], 3)] == [
        SID["TDAY"], 900.0, 700.0, 2.0
    ]


def test_fixture_fundamental_daily_share_factor_uses_the_filing_in_effect():
    rows = _query_trino(
        f"select cast(date as varchar), share_factor "
        f"from {T}.__pit_test_fundamental_daily "
        f"where security_id = '{SID['SPLT']}' order by date;"
    )
    assert len(rows) == 2
    assert [_cell(r, 0) for r in rows] == ["2024-08-10", "2024-08-20"]
    assert [_num(r, 1) for r in rows] == [0.5, 0.5]


def test_income_before_extraordinary_treats_missing_discontinued_ops_as_zero():
    rows = _query_trino(
        f"select security_id, income_before_extraordinary "
        f"from {T}.__pit_test_fundamental_daily "
        f"where (security_id = '{SID['CLSA']}' and date = date '2024-05-10') "
        f"   or (security_id = '{SID['SPLT']}' and date = date '2024-08-10') "
        f"order by security_id;"
    )
    assert len(rows) == 2
    by_security = {_cell(row, 0): row for row in rows}
    assert set(by_security) == {SID["CLSA"], SID["SPLT"]}
    assert _num(by_security[SID["CLSA"]], 1) == pytest.approx(70.0, rel=1e-9)
    assert _num(by_security[SID["SPLT"]], 1) == pytest.approx(100.0, rel=1e-9)


def test_sales_per_share_follows_the_daily_split_basis():
    rows = _query_trino(
        f"select cast(date as varchar), sales_per_share, revenue, shares_basic "
        f"from {T}.__pit_test_fundamental_daily "
        f"where security_id = '{SID['SPLT']}' order by date;"
    )
    assert len(rows) == 2
    before, after = rows
    assert _cell(before, 0) == "2024-08-10"
    assert _num(before, 1) == pytest.approx(1.0, rel=1e-9)
    assert _num(before, 2) == pytest.approx(100.0, rel=1e-9)
    assert _num(before, 3) == pytest.approx(100.0, rel=1e-9)

    assert _cell(after, 0) == "2024-08-20"
    assert _num(after, 1) == pytest.approx(0.25, rel=1e-9)
    assert _num(after, 2) == pytest.approx(100.0, rel=1e-9)
    assert _num(after, 3) == pytest.approx(400.0, rel=1e-9)


def test_fixture_ttm_flow_sums_four_periods_not_five():
    rows = _query_trino(
        "select revenue_ttm, cogs_ttm, gross_profit_ttm, net_income_ttm, "
        "ebit_ttm, ebitda_ttm, cfo_ttm, free_cash_flow_ttm, eps_diluted_ttm_adj "
        f"from {T}.__pit_test_ttm "
        f"where security_id = '{SID['TTM']}' and period_end_date = date '2025-03-31' "
        "and known_from = date '2025-05-01';"
    )
    assert len(rows) == 1
    r = rows[0]
    assert _num(r, 0) == 1400.0
    assert _num(r, 1) == 560.0
    assert _num(r, 2) == 840.0
    assert _num(r, 3) == 336.0
    assert _num(r, 4) == 440.0
    assert _num(r, 5) == 480.0
    assert _num(r, 6) == 420.0
    assert _num(r, 7) == 280.0
    assert abs(_num(r, 8) - 0.336) < 1e-9


def test_fixture_ttm_avg_spans_a_full_year_not_three_quarters():
    rows = _query_trino(
        "select avg_total_assets, avg_inventories, avg_invested_capital, avg_capital_employed "
        f"from {T}.__pit_test_ttm "
        f"where security_id = '{SID['TTM']}' and period_end_date = date '2025-03-31' "
        "and known_from = date '2025-05-01';"
    )
    assert _num(rows[0], 0) == 1200.0
    assert _num(rows[0], 1) == 96.0
    assert _num(rows[0], 2) == 780.0
    assert _num(rows[0], 3) == 960.0


def test_fixture_ttm_short_history_gets_flow_but_not_avg():
    rows = _query_trino(
        f"select revenue_ttm, avg_total_assets from {T}.__pit_test_ttm "
        f"where security_id = '{SID['SHORT']}' and period_end_date = date '2025-03-31' "
        "and known_from = date '2025-05-01';"
    )
    assert _num(rows[0], 0) == 100.0
    assert _cell(rows[0], 1) is None


def test_fixture_ttm_needs_four_periods_not_three():
    rows = _query_trino(
        f"select security_id, revenue_ttm from {T}.__pit_test_ttm "
        f"where security_id = '{SID['SHORT3']}' and period_end_date = date '2024-12-31' "
        "and known_from = date '2025-02-01';"
    )
    assert _cell(rows[0], 0) == SID["SHORT3"]
    assert _cell(rows[0], 1) is None


def test_fixture_ttm_flow_is_null_when_a_present_period_has_no_value():
    rows = _query_trino(
        f"select revenue_ttm, net_income_ttm from {T}.__pit_test_ttm "
        f"where security_id = '{SID['TTMN']}' and period_end_date = date '2024-12-31' "
        "and known_from = date '2025-02-01';"
    )
    assert len(rows) == 1
    assert _cell(rows[0], 0) is None
    assert _num(rows[0], 1) == 240.0


def test_fixture_ttm_restatement_of_an_older_period_updates_later_periods():
    rows = _query_trino(
        f"select cast(known_from as varchar), revenue_ttm from {T}.__pit_test_ttm "
        f"where security_id = '{SID['RSTX']}' and period_end_date = date '2024-12-31' "
        "order by known_from;"
    )
    by_kf = {_cell(r, 0): _cell(r, 1) for r in rows}
    assert "2025-02-01" in by_kf, "thiếu phiên bản trước đính chính"
    assert float(by_kf["2025-02-01"]) == 400.0
    assert "2025-06-01" in by_kf, (
        "THIẾU phiên bản sau đính chính -- tập known_from không phải hợp của cả cửa sổ"
    )
    assert float(by_kf["2025-06-01"]) == 1200.0


def test_fixture_ttm_restatement_does_not_pull_the_window_backwards():
    rows = _query_trino(
        f"select cast(max(period_end_date) as varchar) from {T}.__pit_test_ttm "
        f"where security_id = '{SID['RSTX']}' and known_from = date '2025-06-01';"
    )
    assert _cell(rows[0], 0) == "2024-12-31"


def test_fixture_ttm_eps_and_growth_inputs_do_not_jump_across_a_split():
    rows = _query_trino(
        "select eps_diluted_ttm_adj, eps_diluted_p0, eps_diluted_p4, shares_diluted_p0, shares_diluted_p4 "
        f"from {T}.__pit_test_ttm "
        f"where security_id = '{SID['SPLT']}' and period_end_date = date '2025-03-31' "
        "and known_from = date '2025-05-01';"
    )
    assert [_num(rows[0], i) for i in range(5)] == pytest.approx([0.2, 0.05, 0.05, 400.0, 400.0], rel=1e-9)


def test_fixture_sue_needs_twelve_periods():
    rows = _query_trino(
        f"select standardized_unexpected_earnings from {T}.__pit_test_earnings "
        f"where security_id = '{SID['FEW']}' and period_end_date = date '2024-12-31' "
        "and known_from = date '2025-02-01';"
    )
    assert len(rows) == 1
    assert _cell(rows[0], 0) is None


def test_fixture_sue_is_null_when_seasonal_diffs_have_zero_variance():
    rows = _query_trino(
        f"select security_id, standardized_unexpected_earnings from {T}.__pit_test_earnings "
        f"where security_id = '{SID['SUE']}' and period_end_date = date '2024-12-31';"
    )
    assert _cell(rows[0], 0) == SID["SUE"]
    assert _cell(rows[0], 1) is None


def test_fixture_sue_divides_by_stddev_of_seasonal_diffs_not_of_levels():
    rows = _query_trino(
        f"select standardized_unexpected_earnings from {T}.__pit_test_earnings "
        f"where security_id = '{SID['SUEV']}' and period_end_date = date '2024-12-31';"
    )
    assert abs(_num(rows[0], 0) - 3.741657) < 1e-5


def test_fixture_sue_ignores_a_period_without_eps():
    rows = _query_trino(
        f"select cast(period_end_date as varchar) from {T}.__pit_test_earnings "
        f"where security_id = '{SID['EPSN']}' order by period_end_date desc limit 1;"
    )
    assert _cell(rows[0], 0) == "2024-12-31"
    rows = _query_trino(
        f"select cast(period_end_date as varchar), standardized_unexpected_earnings "
        f"from {T}.__pit_test_earnings "
        f"where security_id = '{SID['EPSN']}' and known_from <= date '2025-05-15' "
        "order by period_end_date desc, known_from desc limit 1;"
    )
    assert _cell(rows[0], 0) == "2024-12-31"
    assert abs(_num(rows[0], 1) - 3.741657) < 1e-5


def test_fixture_ratios_market_cap_uses_shares_outstanding():
    rows = _query_trino(
        f"select market_cap, cap, sharesout, book_value_per_share from {T}.__pit_test_ratios "
        f"where security_id = '{SID['VAL']}';"
    )
    assert len(rows) == 1
    assert _num(rows[0], 0) == pytest.approx(5000.0, rel=1e-9)
    assert _num(rows[0], 1) == pytest.approx(0.005, rel=1e-9)
    assert _num(rows[0], 2) == pytest.approx(0.0001, rel=1e-9)
    assert _num(rows[0], 3) == pytest.approx(6.25, rel=1e-9)


def test_fixture_market_cap_applies_the_share_factor():
    rows = _query_trino(
        f"select market_cap, cap, sharesout from {T}.__pit_test_ratios "
        f"where security_id = '{SID['MIXT']}';"
    )
    assert len(rows) == 1
    assert _num(rows[0], 0) == pytest.approx(2000.0, rel=1e-9)
    assert _num(rows[0], 1) == pytest.approx(0.002, rel=1e-9)
    assert _num(rows[0], 2) == pytest.approx(0.001, rel=1e-9)


def test_fixture_market_cap_is_null_when_share_factor_unknown():
    rows = _query_trino(
        f"select market_cap, cap, sharesout from {T}.__pit_test_ratios "
        f"where security_id = '{SID['SFUN']}';"
    )
    assert len(rows) == 1
    assert _cell(rows[0], 0) is None
    assert _cell(rows[0], 1) is None
    assert _num(rows[0], 2) == pytest.approx(0.001, rel=1e-9)


def test_fixture_ratios_b2_uses_enterprise_value_for_ev_multiples():
    rows = _query_trino(
        f"select enterprise_value, ev_ebitda, pe_ratio from {T}.__pit_test_ratios "
        f"where security_id = '{SID['VAL']}';"
    )
    assert _num(rows[0], 0) == 5200.0
    assert abs(_num(rows[0], 1) - 26.0) < 1e-9
    assert abs(_num(rows[0], 2) - 25.0) < 1e-9


def test_fixture_ratios_pe_puts_ttm_eps_on_the_basis_of_the_date():
    rows = _query_trino(
        f"select pe_ratio from {T}.__pit_test_ratios where security_id = '{SID['SPLR']}';"
    )
    assert abs(_num(rows[0], 0) - 25.0) < 1e-9


def test_fixture_ratios_b2_pe_is_null_when_earnings_negative():
    rows = _query_trino(
        f"select security_id, pe_ratio from {T}.__pit_test_ratios where security_id = '{SID['NEG']}';"
    )
    assert _cell(rows[0], 0) == SID["NEG"]
    assert _cell(rows[0], 1) is None


def test_fixture_ratios_tax_rate_clamps_and_falls_back():
    rows = _query_trino(
        f"select security_id, tax_rate_effective from {T}.__pit_test_ratios "
        f"where security_id in ('{SID['TAXN']}', '{SID['TAXH']}', '{SID['TAXL']}');"
    )
    by = {_cell(r, 0): _num(r, 1) for r in rows}
    assert abs(by[SID["TAXN"]] - 0.25) < 1e-9
    assert by[SID["TAXH"]] == 1.0
    assert abs(by[SID["TAXL"]] - 0.21) < 1e-9


def test_fixture_ratios_altman_is_null_for_financials():
    rows = _query_trino(
        f"select security_id, altman_z_score from {T}.__pit_test_ratios "
        f"where security_id in ('{SID['BANK']}', '{SID['MFG']}');"
    )
    by = {_cell(r, 0): _cell(r, 1) for r in rows}
    assert by[SID["BANK"]] is None
    assert by[SID["MFG"]] is not None


def test_fixture_ratios_cash_ratio_excludes_short_term_investments():
    rows = _query_trino(
        f"select cash_ratio from {T}.__pit_test_ratios where security_id = '{SID['CASH']}';"
    )
    assert abs(_num(rows[0], 0) - 0.5) < 1e-9


def test_fixture_ratios_ccc():
    rows = _query_trino(
        "select asset_turnover, inventory_turnover, receivables_turnover, "
        "payables_turnover, days_inventory_outstanding, days_sales_outstanding, "
        "days_payable_outstanding, cash_conversion_cycle, fixed_asset_turnover "
        f"from {T}.__pit_test_ratios where security_id = '{SID['EFF']}';"
    )
    assert len(rows) == 1
    expected = [0.5, 18.25, 36.5, 73.0, 20.0, 10.0, 5.0, 25.0, 7.3]
    assert [_num(rows[0], i) for i in range(9)] == pytest.approx(expected, abs=1e-9)


def test_fixture_ratios_qoq_works_with_two_periods_while_yoy_needs_five():
    rows = _query_trino(
        f"select revenue_growth_qoq, revenue_growth_yoy from {T}.__pit_test_ratios "
        f"where security_id = '{SID['NEW']}';"
    )
    assert abs(_num(rows[0], 0) - 0.2) < 1e-9
    assert _cell(rows[0], 1) is None


def test_fixture_ratios_quality_ratios_null_out_when_both_sides_negative():
    rows = _query_trino(
        f"select security_id, cfo_to_net_income from {T}.__pit_test_ratios "
        f"where security_id = '{SID['LOSS']}';"
    )
    assert _cell(rows[0], 0) == SID["LOSS"]
    assert _cell(rows[0], 1) is None


def test_fixture_ratios_negative_ratio_outside_positive_and_sign_aware_keeps_its_sign():
    rows = _query_trino(
        f"select security_id, net_margin from {T}.__pit_test_ratios where security_id = '{SID['NEG']}';"
    )
    assert _cell(rows[0], 0) == SID["NEG"]
    assert abs(_num(rows[0], 1) - (-0.15)) < 1e-9


def test_fixture_ratios_capex_to_revenue_follows_the_sign_of_net_capex():
    rows = _query_trino(
        f"select capex_to_revenue from {T}.__pit_test_ratios "
        f"where security_id = '{SID['SPLT']}' and date = date '2024-08-10';"
    )
    assert len(rows) == 1
    val = _num(rows[0], 0)
    assert val < 0.0
    assert val == pytest.approx(-0.02, rel=1e-9)
