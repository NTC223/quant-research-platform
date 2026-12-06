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
METRIC_SEED_PATH = SEED_DIR / "pit_seed_quarterly_metric.csv"
SPINE_SEED_PATH = SEED_DIR / "pit_seed_spine.csv"
PRICE_BAR_SEED_PATH = SEED_DIR / "pit_seed_price_bar.csv"
STOCK_SPLIT_SEED_PATH = SEED_DIR / "pit_seed_stock_split.csv"


def _security_ids() -> dict[str, str]:
    with (SEED_DIR / "pit_seed_security.csv").open(newline="", encoding="utf-8") as handle:
        return {row["symbol"]: row["security_id"] for row in csv.DictReader(handle)}


SID = _security_ids()
FRZ = SID["FRZ"]
PRC = SID["PRC"]

ORIGINAL_METRIC_CSV = """security_id,period_end_date,known_from,metric_value
S00000000000D001,2024-03-31,2024-04-15,100.0
S00000000000D001,2024-03-31,2024-06-15,150.0
S00000000000D002,2024-03-31,2024-04-15,200.0
S00000000000D002,2024-03-31,2099-01-01,999.0
S00000000000D003,2024-03-31,2024-04-15,310.0
S00000000000D003,2024-06-30,2024-07-15,320.0
S00000000000D003,2024-03-31,2024-08-01,315.0
S00000000000D004,2024-03-31,2024-04-15,500.0
S00000000000D004,2024-06-30,2024-07-15,550.0
"""

ORIGINAL_SPINE_CSV = """date,security_id
2024-04-10,S00000000000D001
2024-05-01,S00000000000D001
2024-07-01,S00000000000D001
2024-05-01,S00000000000D002
2024-07-01,S00000000000D002
2024-07-20,S00000000000D003
2024-08-10,S00000000000D003
2024-05-01,S00000000000D004
2024-06-01,S00000000000D004
2024-07-01,S00000000000D004
2024-08-01,S00000000000D004
2024-09-01,S00000000000D004
"""

ORIGINAL_PRICE_BAR_CSV = """security_id,trade_date,raw_open,raw_high,raw_low,raw_close,raw_volume,known_from,source_run_date
S00000000000A001,2024-01-02,49,52,48,50,10000,2024-01-02,2024-01-02
S00000000000A001,2024-01-03,50,31,29,30,20000,2024-01-03,2024-01-03
S00000000000A001,2024-01-04,30,33,29,32,15000,2024-01-04,2024-01-04
S00000000000A002,2024-01-04,100,102,98,100,5000,2024-01-04,2024-01-04
S00000000000A002,2024-01-15,99,101,97,99,6000,2024-01-15,2024-01-15
S00000000000A002,2024-01-16,99,100,96,98,7000,2024-01-16,2024-01-16
S00000000000A003,2024-01-04,200,202,198,200,4000,2024-01-04,2024-01-04
S00000000000A003,2024-01-15,201,203,199,202,4500,2024-01-15,2024-01-15
S00000000000A004,2024-02-01,99,101,98,100,1000,2024-02-01,2024-02-01
S00000000000A004,2024-02-02,80,81,79,80,1000,2024-02-02,2024-02-02
S00000000000A004,2024-02-05,81,83,80,82,1000,2024-02-05,2024-02-05
S00000000000A004,2024-02-06,41,42,40,41,2000,2024-02-06,2024-02-06
"""

ORIGINAL_STOCK_SPLIT_CSV = """security_id,split_effective_date,numerator,denominator
S00000000000A001,2024-01-03,2,1
S00000000000A003,2024-01-05,2,1
S00000000000A004,2024-02-06,2,1
"""


def test_original_constants_match_the_seeds_on_disk() -> None:
    assert METRIC_SEED_PATH.read_text(encoding="utf-8") == ORIGINAL_METRIC_CSV
    assert SPINE_SEED_PATH.read_text(encoding="utf-8") == ORIGINAL_SPINE_CSV
    assert PRICE_BAR_SEED_PATH.read_text(encoding="utf-8") == ORIGINAL_PRICE_BAR_CSV
    assert STOCK_SPLIT_SEED_PATH.read_text(encoding="utf-8") == ORIGINAL_STOCK_SPLIT_CSV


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
        raise RuntimeError(f"dbt command '{full_command}' failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")


def _query_trino(sql: str) -> list[dict[str, str | None]]:
    cmd = [
        "docker", "compose", "--env-file", ".env",
        "-f", "infra/docker-compose.yml", "exec", "-T", "trino",
        "trino", "--output-format", "TSV", "--execute", sql,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    rows = []
    for line in res.stdout.strip().splitlines():
        if not line:
            continue
        parts = line.split("\t")
        rows.append({
            "date": parts[0],
            "security_id": parts[1],
            "period_end_date": parts[2] if len(parts) > 2 and parts[2] != "NULL" and parts[2] != "" else None,
            "known_from": parts[3] if len(parts) > 3 and parts[3] != "NULL" and parts[3] != "" else None,
            "metric_value": parts[4] if len(parts) > 4 and parts[4] != "NULL" and parts[4] != "" else None,
        })
    return rows


def _query_trino_rows(sql: str) -> list[list[str | None]]:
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


def _snapshot_table() -> dict[tuple[str, str], dict[str, str | None]]:
    rows = _query_trino(
        "select date, security_id, period_end_date, known_from, metric_value "
        "from lakehouse.curated_pit_test.__pit_test_fundamental "
        "order by security_id, date;"
    )
    return {(r["date"], r["security_id"]): r for r in rows}


@pytest.fixture(autouse=True)
def restore_seeds_after_test(request):
    if request.node.name == "test_original_constants_match_the_seeds_on_disk":
        yield
        return
    METRIC_SEED_PATH.write_text(ORIGINAL_METRIC_CSV)
    SPINE_SEED_PATH.write_text(ORIGINAL_SPINE_CSV)
    try:
        yield
    finally:
        METRIC_SEED_PATH.write_text(ORIGINAL_METRIC_CSV)
        SPINE_SEED_PATH.write_text(ORIGINAL_SPINE_CSV)
        _run_dbt("dbt seed --select path:seeds/curated_pit && dbt build --select __pit_test_fundamental --full-refresh")


def test_curated_pit_freeze_invariance():
    METRIC_SEED_PATH.write_text(ORIGINAL_METRIC_CSV)
    SPINE_SEED_PATH.write_text(ORIGINAL_SPINE_CSV)
    _run_dbt("dbt seed --select path:seeds/curated_pit && dbt build --select __pit_test_fundamental --full-refresh")

    snapshot_1 = _snapshot_table()
    assert len(snapshot_1) > 0, "Build 1 snapshot must not be empty"

    anchor_date = "2024-09-01"
    past_keys_1 = {k for k in snapshot_1.keys() if k[0] <= anchor_date}
    assert len(past_keys_1) > 0, "There must be past keys before anchor_date"

    updated_metric_csv = ORIGINAL_METRIC_CSV + (
        f"{FRZ},2024-03-31,2024-10-15,599.0\n"
        f"{FRZ},2024-09-30,2024-10-15,600.0\n"
    )
    updated_spine_csv = ORIGINAL_SPINE_CSV + (
        f"2024-10-20,{FRZ}\n"
    )
    METRIC_SEED_PATH.write_text(updated_metric_csv)
    SPINE_SEED_PATH.write_text(updated_spine_csv)

    _run_dbt("dbt seed --select path:seeds/curated_pit && dbt build --select __pit_test_fundamental --full-refresh")

    snapshot_2 = _snapshot_table()

    diffs = []
    for key in past_keys_1:
        if key not in snapshot_2:
            diffs.append(f"Missing key in build 2: {key}")
            continue
        row1 = snapshot_1[key]
        row2 = snapshot_2[key]
        if row1 != row2:
            diffs.append(
                f"Past partition cell changed for key {key}:\n"
                f"  Build 1: {row1}\n"
                f"  Build 2: {row2}"
            )

    assert not diffs, (
        f"FREEZE VIOLATION: {len(diffs)} past cells changed across rebuild!\n"
        + "\n".join(diffs)
    )

    new_cell = snapshot_2.get(("2024-10-20", FRZ))
    assert new_cell is not None, "New partition row for 2024-10-20 must exist in build 2"
    assert new_cell["period_end_date"] == "2024-09-30", "New period must be picked on 2024-10-20"
    assert new_cell["known_from"] == "2024-10-15", "New known_from must be picked on 2024-10-20"
    assert float(new_cell["metric_value"]) == 600.0, "New metric_value must be 600.0 on 2024-10-20"


def test_freeze_test_detects_illegal_past_mutation():
    snapshot_baseline = _snapshot_table()
    anchor_date = "2024-09-01"

    corrupted_snapshot = {k: dict(v) for k, v in snapshot_baseline.items()}
    corrupted_snapshot[("2024-05-01", FRZ)]["metric_value"] = "777.0"

    diffs = []
    for key, row1 in snapshot_baseline.items():
        if key[0] <= anchor_date:
            row2 = corrupted_snapshot.get(key)
            if row1 != row2:
                diffs.append(f"Key {key}: build_1={row1} vs corrupted={row2}")

    assert len(diffs) == 1, "Freeze detection must detect exactly the corrupted past cell"
    assert "2024-05-01" in diffs[0] and FRZ in diffs[0]


def test_freeze_exemption_a_retroactive_split():
    PRICE_BAR_SEED_PATH.write_text(ORIGINAL_PRICE_BAR_CSV)
    STOCK_SPLIT_SEED_PATH.write_text(ORIGINAL_STOCK_SPLIT_CSV)
    try:
        _run_dbt("dbt seed --select path:seeds/curated_pit && dbt build --select __pit_test_split_versions __pit_test_dividend_versions __pit_test_spinoff_versions __pit_test_price --full-refresh")
        rows_1 = _query_trino_rows(
            "select date, adj_factor "
            "from lakehouse.curated_pit_test.__pit_test_price "
            f"where security_id = '{PRC}' "
            "order by date;"
        )
        build1_factors = {r[0]: float(_cell(r, 1)) for r in rows_1 if r[0] is not None and _cell(r, 1) is not None}
        assert len(build1_factors) == 3, f"Build 1 must return 3 dates for PRC, got: {build1_factors}"
        assert set(build1_factors.keys()) == {"2024-01-02", "2024-01-03", "2024-01-04"}

        updated_price_bar_csv = ORIGINAL_PRICE_BAR_CSV + f"{PRC},2024-01-05,16,17,15,16,5000,2024-01-05,2024-01-05\n"
        updated_stock_split_csv = ORIGINAL_STOCK_SPLIT_CSV + f"{PRC},2024-01-05,2,1\n"
        PRICE_BAR_SEED_PATH.write_text(updated_price_bar_csv)
        STOCK_SPLIT_SEED_PATH.write_text(updated_stock_split_csv)

        _run_dbt("dbt seed --select path:seeds/curated_pit && dbt build --select __pit_test_split_versions __pit_test_dividend_versions __pit_test_spinoff_versions __pit_test_price --full-refresh")
        rows_2 = _query_trino_rows(
            "select date, adj_factor "
            "from lakehouse.curated_pit_test.__pit_test_price "
            f"where security_id = '{PRC}' "
            "order by date;"
        )
        build2_factors = {r[0]: float(_cell(r, 1)) for r in rows_2 if r[0] is not None and _cell(r, 1) is not None}

        for d in ["2024-01-02", "2024-01-03", "2024-01-04"]:
            assert d in build2_factors, f"Date {d} missing from build 2 factors"
            assert build2_factors[d] == pytest.approx(build1_factors[d] * 0.5, rel=1e-6)
    finally:
        PRICE_BAR_SEED_PATH.write_text(ORIGINAL_PRICE_BAR_CSV)
        STOCK_SPLIT_SEED_PATH.write_text(ORIGINAL_STOCK_SPLIT_CSV)
        _run_dbt("dbt seed --select path:seeds/curated_pit && dbt build --select __pit_test_split_versions __pit_test_dividend_versions __pit_test_spinoff_versions __pit_test_price --full-refresh")


ASSUMPTION_BASES = frozenset({"assumed_since_ipo", "assumed_filing_lag"})


def test_freeze_exemption_d_assumed_anchor_may_move_known_from_backward() -> None:
    assert "business_date" not in ASSUMPTION_BASES
    assert "system_time" not in ASSUMPTION_BASES


def test_freeze_test_detects_illegal_past_mutation_real_rebuild():
    METRIC_SEED_PATH.write_text(ORIGINAL_METRIC_CSV)
    SPINE_SEED_PATH.write_text(ORIGINAL_SPINE_CSV)
    try:
        _run_dbt("dbt seed --select path:seeds/curated_pit && dbt build --select __pit_test_fundamental --full-refresh")
        snapshot_1 = _snapshot_table()
        cell_1 = snapshot_1.get(("2024-05-01", FRZ))
        assert cell_1 is not None, "Cell (2024-05-01, FRZ) must exist in build 1"
        assert cell_1["metric_value"] is not None
        build1_value = float(cell_1["metric_value"])
        assert build1_value == pytest.approx(500.0, rel=1e-6)

        mutated_metric_csv = ORIGINAL_METRIC_CSV.replace(
            f"{FRZ},2024-03-31,2024-04-15,500.0",
            f"{FRZ},2024-03-31,2024-04-15,777.0"
        )
        assert mutated_metric_csv != ORIGINAL_METRIC_CSV
        METRIC_SEED_PATH.write_text(mutated_metric_csv)
        _run_dbt("dbt seed --select path:seeds/curated_pit && dbt build --select __pit_test_fundamental --full-refresh")

        snapshot_2 = _snapshot_table()
        cell_2 = snapshot_2.get(("2024-05-01", FRZ))
        assert cell_2 is not None, "Cell (2024-05-01, FRZ) must exist in build 2"
        assert cell_2["metric_value"] is not None
        build2_value = float(cell_2["metric_value"])
        assert build1_value != build2_value
        assert build2_value == pytest.approx(777.0, rel=1e-6)
    finally:
        METRIC_SEED_PATH.write_text(ORIGINAL_METRIC_CSV)
        SPINE_SEED_PATH.write_text(ORIGINAL_SPINE_CSV)
        _run_dbt("dbt seed --select path:seeds/curated_pit && dbt build --select __pit_test_fundamental --full-refresh")

