from __future__ import annotations

import csv
from datetime import date
import json
from pathlib import Path
import re
from typing import Any

import pytest
import yaml

from pipelines.raw.contract import load_contract
from pipelines.raw.csv_landing import (
    _LANDING_PATH,
    check_header,
    csv_source_columns,
    select_csv_files,
    success_times,
)
from tests.replay.build_landing import build_all_landing


CONTRACTS_ROOT = Path("contracts/raw")

CSV_ENDPOINTS = [
    ("sharadar", "tickers"),
    ("sharadar", "stocks"),
    ("sharadar", "daily"),
    ("sharadar", "actions"),
    ("sharadar", "fundamentals"),
    ("alpaca", "daily_bars"),
]

SHARADAR_ACTIONS_SENTINEL_CONTRATICKER = "N/A"
SHARADAR_ACTIONS_SENTINEL_CONTRANAME = "N/A"


def _parse_field(val: str, expected_type: str) -> None:
    if val is None or val == "":
        return
    if expected_type == "date":
        date.fromisoformat(val)
    elif expected_type == "double":
        float(val)
    elif expected_type == "bigint":
        int(val)
    elif expected_type == "string":
        pass


@pytest.fixture(scope="module")
def generated_landing(tmp_path_factory) -> Path:
    out_dir = tmp_path_factory.mktemp("replay_landing")
    build_all_landing(out_dir)
    return out_dir


def test_landing_csv_endpoints_structure_and_contract(generated_landing: Path) -> None:
    for source, endpoint in CSV_ENDPOINTS:
        endpoint_dir = generated_landing / source / endpoint
        assert endpoint_dir.is_dir(), f"Thư mục {endpoint_dir} không tồn tại"

        contract_path = CONTRACTS_ROOT / source / f"raw_{source}_{endpoint}.schema.yaml"
        contract = load_contract(contract_path)
        required_cols = csv_source_columns(contract)
        col_type_by_source = {
            c["source"]: c["type"]
            for c in contract.get("columns", [])
            if "source" in c and not str(c["source"]).startswith("@")
        }
        non_nullable_source_cols = {
            c.get("source", c["name"])
            for c in contract.get("columns", [])
            if c.get("nullable") is False and "source" in c and not str(c["source"]).startswith("@")
        }

        all_files = sorted(p for p in endpoint_dir.rglob("*") if p.is_file())
        file_paths_str = [p.as_posix() for p in all_files]

        for p_str in file_paths_str:
            match = _LANDING_PATH.search(p_str)
            assert match is not None, f"Đường dẫn {p_str} không khớp _LANDING_PATH regex"

        mtimes = {p_str: 1000 for p_str in file_paths_str}
        completed_pairs = success_times(mtimes)
        assert len(completed_pairs) > 0, f"Không tìm thấy _SUCCESS.json nào cho {source}.{endpoint}"

        meta_files = [p for p in all_files if p.name.endswith(".meta.json")]
        metas = {p.as_posix(): json.loads(p.read_text(encoding="utf-8")) for p in meta_files}

        for pair in sorted(completed_pairs):
            r_date, slot_id, mode = pair
            if (endpoint_dir / f"dt={r_date}" / f"slot={slot_id}" / mode / "_SUCCESS.json").is_file():
                success_file = endpoint_dir / f"dt={r_date}" / f"slot={slot_id}" / mode / "_SUCCESS.json"
            else:
                success_file = endpoint_dir / f"dt={r_date}" / mode / "_SUCCESS.json"
            assert success_file.is_file()
            marker = json.loads(success_file.read_text(encoding="utf-8"))
            for key in ["source", "endpoint", "run_date", "mode", "file_count", "row_count", "finished_at"]:
                assert key in marker, f"_SUCCESS.json thiếu khoá {key} tại {success_file}"
            assert marker["source"] == source
            assert marker["endpoint"] == endpoint
            assert marker["run_date"] == r_date
            assert marker["mode"] == mode

            files, warnings = select_csv_files(file_paths_str, metas, pair)
            assert len(warnings) == 0, f"Cảnh báo khi chọn CSV: {warnings}"
            assert len(files) > 0, f"Không có file CSV nào cho ({r_date}, {slot_id}, {mode})"

            total_csv_rows = 0
            for item in files:
                assert item.path.endswith(".csv")
                missing, extra = check_header(item.header, required_cols)
                assert len(missing) == 0, f"{item.path} thiếu cột contract: {missing}"
                assert len(extra) == 0, f"{item.path} thừa cột ngoài contract: {extra}"

                csv_p = Path(item.path)
                with csv_p.open("r", encoding="utf-8") as f:
                    reader = csv.DictReader(f)
                    rows = list(reader)
                    total_csv_rows += len(rows)

                    for row in rows:
                        for col_name, val in row.items():
                            if col_name in non_nullable_source_cols:
                                assert val is not None and val != "", (
                                    f"Cột contract bắt buộc '{col_name}' bị rỗng tại {item.path}"
                                )
                            if col_name in col_type_by_source:
                                exp_type = col_type_by_source[col_name]
                                _parse_field(val, exp_type)

            assert marker["row_count"] == total_csv_rows, (
                f"_SUCCESS.json ghi {marker['row_count']} dòng nhưng thực tế CSV có {total_csv_rows} dòng tại {pair}"
            )


def test_landing_fred_structure_and_payload(generated_landing: Path) -> None:
    fred_dir = generated_landing / "fred" / "series_observations"
    assert fred_dir.is_dir()

    contract_path = CONTRACTS_ROOT / "fred" / "raw_fred_series_observations.schema.yaml"
    contract = load_contract(contract_path)

    run_dirs = sorted(p for p in fred_dir.glob("dt=*") if p.is_dir())
    assert len(run_dirs) > 0, "Không tìm thấy thư mục dt=... nào cho FRED"

    for r_dir in run_dirs:
        success_file = r_dir / "_SUCCESS.json"
        assert success_file.is_file(), f"Thiếu _SUCCESS.json trong {r_dir}"
        marker = json.loads(success_file.read_text(encoding="utf-8"))
        for key in ["source", "endpoint", "run_date", "mode", "series_count", "finished_at"]:
            assert key in marker, f"FRED marker thiếu khoá {key} tại {success_file}"

        series_files = sorted(p for p in r_dir.glob("*.json") if p.name != "_SUCCESS.json")
        assert len(series_files) == marker["series_count"]

        for s_file in series_files:
            envelope = json.loads(s_file.read_text(encoding="utf-8"))
            for key in ["source", "endpoint", "run_date", "partition_key", "response_status", "payload"]:
                assert key in envelope, f"Envelope thiếu {key} tại {s_file}"
            assert envelope["response_status"] == 200
            assert "observations" in envelope["payload"]
            for obs in envelope["payload"]["observations"]:
                assert "date" in obs
                assert "realtime_start" in obs
                assert "realtime_end" in obs
                assert "value" in obs
                assert obs["date"] is not None and obs["date"] != "", f"Cột bắt buộc 'date' bị rỗng trong FRED envelope {s_file}"
                assert obs["realtime_start"] is not None and obs["realtime_start"] != "", f"Cột bắt buộc 'realtime_start' bị rỗng trong FRED envelope {s_file}"
                date.fromisoformat(obs["date"])
                date.fromisoformat(obs["realtime_start"])


def test_landing_required_columns_and_measured_sentinels(generated_landing: Path) -> None:
    actions_dir = generated_landing / "sharadar" / "actions"
    assert actions_dir.is_dir()
    actions_csvs = sorted(actions_dir.rglob("*.csv"))
    assert len(actions_csvs) > 0, "Không tìm thấy file CSV actions nào trong landing"

    has_sentinel_actions = False
    has_real_contra_actions = False

    for csv_path in actions_csvs:
        with csv_path.open("r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                assert row["contraticker"] != "", f"contraticker rỗng tại {csv_path}"
                assert row["contraname"] != "", f"contraname rỗng tại {csv_path}"

                action_type = row.get("action")
                if action_type in ("split", "dividend"):
                    assert row["contraticker"] == SHARADAR_ACTIONS_SENTINEL_CONTRATICKER, (
                        f"Action '{action_type}' phải dùng giá trị canh '{SHARADAR_ACTIONS_SENTINEL_CONTRATICKER}' "
                        f"nhưng nhận '{row['contraticker']}' tại {csv_path}"
                    )
                    assert row["contraname"] == SHARADAR_ACTIONS_SENTINEL_CONTRANAME, (
                        f"Action '{action_type}' phải dùng giá trị canh '{SHARADAR_ACTIONS_SENTINEL_CONTRANAME}' "
                        f"nhưng nhận '{row['contraname']}' tại {csv_path}"
                    )
                    has_sentinel_actions = True
                elif action_type == "acquisitionby":
                    assert row["contraticker"] != SHARADAR_ACTIONS_SENTINEL_CONTRATICKER
                    assert row["contraname"] != SHARADAR_ACTIONS_SENTINEL_CONTRANAME
                    has_real_contra_actions = True

    assert has_sentinel_actions, "Fixture landing phải có ít nhất 1 dòng action dùng giá trị canh 'N/A'"
    assert has_real_contra_actions, "Fixture landing phải có ít nhất 1 dòng action có bên đối ứng thật (Case 18)"

    fundamentals_dir = generated_landing / "sharadar" / "fundamentals"
    assert fundamentals_dir.is_dir()
    fundamentals_csvs = sorted(fundamentals_dir.rglob("*.csv"))
    assert len(fundamentals_csvs) > 0, "Không tìm thấy file CSV fundamentals nào trong landing"

    fiscalperiod_pattern = re.compile(r"^\d{4}-(Q[1-4]|FY)$")
    fundamentals_row_count = 0

    for csv_path in fundamentals_csvs:
        with csv_path.open("r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                fundamentals_row_count += 1
                fp = row.get("fiscalperiod")
                assert fp is not None and fiscalperiod_pattern.match(fp), (
                    f"Cột fiscalperiod tại {csv_path} phải khớp regex '^\\d{{4}}-(Q[1-4]|FY)$', nhưng nhận '{fp}'"
                )

    assert fundamentals_row_count > 0, "Fixture landing phải có ít nhất 1 dòng fundamentals"


def test_landing_main_runs_no_duplicate_keys_and_r5_stocks_complete(generated_landing: Path) -> None:
    from tests.replay.scenario import RUN_R5

    for ep in ["stocks", "daily"]:
        ep_dir = generated_landing / "sharadar" / ep
        assert ep_dir.is_dir(), f"Thư mục {ep_dir} không tồn tại"
        for csv_path in sorted(ep_dir.rglob("*.csv")):
            with csv_path.open("r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                seen_keys = set()
                for row in reader:
                    key = (row["ticker"], row["date"])
                    assert key not in seen_keys, (
                        f"Phát hiện trùng khoá (ticker, date)={key} trong file {csv_path}"
                    )
                    seen_keys.add(key)

    r5_stocks_path = generated_landing / "sharadar" / "stocks" / "dt=2026-11-27" / "incremental" / "page-00000.csv"
    assert r5_stocks_path.is_file(), f"File {r5_stocks_path} không tồn tại"
    with r5_stocks_path.open("r", encoding="utf-8") as f:
        r5_rows = list(csv.DictReader(f))

    expected_r5_count = len(RUN_R5.deliveries[("sharadar", "stocks")])
    assert len(r5_rows) == expected_r5_count == 8, (
        f"stocks dt=2026-11-27 có {len(r5_rows)} dòng, kỳ vọng {expected_r5_count}"
    )


def test_build_all_landing_raises_on_colliding_runspecs(tmp_path: Path) -> None:
    from tests.replay.scenario import ALL_RUNS, RUN_R5, RUN_R5B

    out_dir = tmp_path / "colliding"

    with pytest.raises(ValueError, match="Trùng đường dẫn landing"):
        build_all_landing(out_dir, runs=[RUN_R5, RUN_R5B])

    with pytest.raises(ValueError, match="Trùng đường dẫn landing"):
        build_all_landing(out_dir, runs=ALL_RUNS)

