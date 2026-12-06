from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

import pytest

from tests.replay.scenario import (
    ALL_CASES,
    ALL_RUNS,
    RUNS,
    SECURITIES,
    TRADING_SESSIONS,
)

EXPECTED_DIR = Path("tests/replay/expected")


def _read_csv(filename: str) -> list[dict[str, str]]:
    path = EXPECTED_DIR / filename
    assert path.is_file(), f"File {path} không tồn tại"
    with path.open("r", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_all_24_cases_covered() -> None:
    assert len(ALL_CASES) == 24
    numbers = {c.case_number for c in ALL_CASES}
    assert numbers == set(range(1, 25))

    for case in ALL_CASES:
        assert len(case.runs) > 0
        assert len(case.symbols) > 0
        assert len(case.permatickers) > 0
        assert len(case.endpoints) > 0
        assert len(case.description) > 0


def test_expected_load_log_self_consistency() -> None:
    rows = _read_csv("expected_load_log.csv")
    assert len(rows) > 0

    for r in rows:
        delivered = int(r["rows_delivered"])
        duplicate = int(r["rows_duplicate"])
        unresolved = int(r["rows_unresolved"])
        refused = int(r["rows_refused"])
        new = int(r["rows_new"])
        changed = int(r["rows_changed"])
        unchanged = int(r["rows_unchanged"])
        removed = int(r["rows_removed"])

        assert delivered >= 0
        assert duplicate >= 0
        assert unresolved >= 0
        assert refused >= 0
        assert new >= 0
        assert changed >= 0
        assert unchanged >= 0
        assert removed >= 0

        computed = unresolved + duplicate + refused + new + changed + unchanged
        assert delivered == computed, (
            f"Lệch kế toán tại {r['run_date']} {r['source']}.{r['endpoint']}: "
            f"delivered ({delivered}) != sum ({computed})"
        )


def test_expected_load_log_matches_scenario_deliveries() -> None:
    rows = _read_csv("expected_load_log.csv")

    scenario_delivered_counts: dict[tuple[str, str, str], int] = {}
    for run in RUNS:
        for (src, ep), delivered_rows in run.deliveries.items():
            key = (run.run_date, src, ep)
            scenario_delivered_counts[key] = scenario_delivered_counts.get(key, 0) + len(delivered_rows)

    log_counts: dict[tuple[str, str, str], int] = {}
    for r in rows:
        key = (r["run_date"], r["source"], r["endpoint"])
        log_counts[key] = int(r["rows_delivered"])

    assert log_counts == scenario_delivered_counts, (
        f"Lệch giữa expected_load_log và kịch bản scenario:\n"
        f"Trong log: {log_counts}\nTrong kịch bản: {scenario_delivered_counts}"
    )


def test_expected_raw_keys_exist_in_scenario() -> None:
    valid_permatickers = {info["permaticker"] for info in SECURITIES.values()}

    for k in range(6):
        stocks_rows = _read_csv(f"expected_raw_stocks_R{k}.csv")
        for r in stocks_rows:
            pt = int(r["permaticker"])
            assert pt in valid_permatickers, f"Permaticker {pt} không có trong kịch bản"
            assert r["valid_from_run"] in [run.run_date for run in RUNS]
            if r["valid_to_run"]:
                assert r["valid_to_run"] in [run.run_date for run in RUNS]

        actions_rows = _read_csv(f"expected_raw_actions_R{k}.csv")
        for r in actions_rows:
            pt = int(r["permaticker"])
            assert pt in valid_permatickers, f"Permaticker {pt} không có trong kịch bản"


def test_expected_std_and_mart_consistency() -> None:
    valid_symbols = set(SECURITIES.keys()) | {"FXC_NEW", "FXD_NEW"}

    std_price = _read_csv("expected_std_tx_daily_price_bar.csv")
    for r in std_price:
        assert r["security_id"] in valid_symbols

    std_splits = _read_csv("expected_std_ev_stock_split.csv")
    for r in std_splits:
        assert r["security_id"] in valid_symbols
        assert float(r["numerator"]) > 0

    std_divs = _read_csv("expected_std_ev_cash_dividend.csv")
    for r in std_divs:
        assert r["security_id"] in valid_symbols
        assert float(r["dividend"]) > 0

    std_sec = _read_csv("expected_std_pd_security.csv")
    assert len(std_sec) == 9
    for r in std_sec:
        assert r["security_id"] in valid_symbols

    mart_alpha = _read_csv("expected_mart_alpha_fields.csv")
    for r in mart_alpha:
        assert r["security_id"] in valid_symbols
        assert float(r["raw_close"]) > 0
        assert float(r["raw_volume"]) > 0
        assert r["adv20"] == "" or float(r["adv20"]) > 0
        assert float(r["price_basis_factor"]) > 0
        assert float(r["split_basis_factor"]) > 0

    mart_univ = _read_csv("expected_mart_universe_membership.csv")
    for r in mart_univ:
        assert r["security_id"] in valid_symbols
        assert r["in_top3000"].lower() == "true"


def test_all_runs_cover_enabled_endpoints_or_allow_missing() -> None:
    import datetime as dt
    import yaml
    from pipelines.modeling.build_plan import LoadLogRun, enabled_endpoints, source_gate

    sources_config = yaml.safe_load(Path("configs/sources/data_sources.yaml").read_text(encoding="utf-8"))
    enabled = enabled_endpoints(sources_config)

    log_rows = _read_csv("expected_load_log.csv")
    runs = [
        LoadLogRun(
            source=r["source"],
            endpoint=r["endpoint"],
            run_date=dt.date.fromisoformat(r["run_date"]),
            mode=r["mode"],
            applied_at=dt.datetime.fromisoformat(r["run_date"] + "T00:00:00+00:00"),
        )
        for r in log_rows
    ]

    for run_spec in RUNS:
        r_date = dt.date.fromisoformat(run_spec.run_date)
        missing_allowed = source_gate(
            runs=runs,
            enabled=enabled,
            run_date=r_date,
            allow_missing=set(run_spec.allow_missing),
        )
        expected_missing = {f"{s}.{e}" for s, e in enabled} - {f"{s}.{e}" for (s, e) in run_spec.deliveries.keys()}
        assert set(missing_allowed) == (expected_missing & set(run_spec.allow_missing))


def test_i3_d9_recompute_with_mock_captures(tmp_path: Path) -> None:
    import datetime as dt
    import polars as pl
    from scripts.dev.check_recompute_invariant import get_d9_tables
    from tests.replay.test_replay import test_c_invariant_i3_d9_recompute

    d9_tables = get_d9_tables()
    caps_by_run: dict[str, dict[str, str]] = {}
    for r in range(6):
        r_caps: dict[str, str] = {}
        for t in d9_tables:
            full_name = f"fx_cur.{t}"
            p = tmp_path / f"r{r}_{t}.parquet"
            df = pl.DataFrame({"date": [dt.date(2026, 10, 1)], "security_id": ["S1"], "val": [100.0]})
            df.write_parquet(p)
            r_caps[full_name] = str(p)
        caps_by_run[f"R{r}"] = r_caps

    mock_runs = {
        f"R{r}": {
            "gate": {"curated_vars": {"recompute_from": "2026-11-01"}},
            "captures": caps_by_run[f"R{r}"],
            "snapshots": {},
        }
        for r in range(6)
    }
    replay_execution = {"catalog": None, "stepwise": {"runs": mock_runs}}
    test_c_invariant_i3_d9_recompute(replay_execution)

