from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock
import psycopg2.extras
import pytest

from scripts.dev.rule_resim import (
    QUIET_HOURS_END,
    QUIET_HOURS_START,
    RealDbClient,
    VN_TZ,
    build_self_correlation_event,
    build_simulation_created_event,
    dispatch_batch,
    extract_artifact,
    get_db_dsn,
    is_version_already_resimulated,
    parse_args,
    run_resim_workflow,
    select_versions_to_resim,
    should_publish_self_correlation,
    should_stop_for_night_slot,
)


def test_select_versions_by_status_and_explicit_ids():
    candidates = [
        {"id": 1, "status": "simulated", "latest_is_run": {"id": 101, "status": "success", "trigger_type": "manual"}},
        {"id": 2, "status": "live", "latest_is_run": {"id": 102, "status": "success", "trigger_type": "manual"}},
        {"id": 3, "status": "draft", "latest_is_run": {"id": 103, "status": "success", "trigger_type": "manual"}},
        {"id": 4, "status": "decommissioned", "latest_is_run": {"id": 104, "status": "success", "trigger_type": "manual"}},
        {"id": 5, "status": "simulated", "latest_is_run": None},
    ]

    selected = select_versions_to_resim(candidates, statuses=["simulated", "live"])
    selected_ids = [v["id"] for v in selected]
    assert selected_ids == [1, 2], "Chỉ chọn simulated và live có IS run manual thành công"

    selected_explicit = select_versions_to_resim(
        candidates,
        statuses=["simulated", "live"],
        alpha_ids=[2, 3],
    )
    assert [v["id"] for v in selected_explicit] == [2], "Chỉ chọn version nằm trong alpha_ids VÀ thoả mãn status"


def test_skip_version_already_has_successful_rule_resim_v2():
    runs_v2_success = [
        {"id": 201, "rule_resim": True, "status": "success", "portfolio_rule_version": "2"},
    ]
    assert is_version_already_resimulated(runs_v2_success) is True

    runs_v2_failed = [
        {"id": 202, "rule_resim": True, "status": "failed", "portfolio_rule_version": "2"},
    ]
    assert is_version_already_resimulated(runs_v2_failed) is False

    runs_v1_success = [
        {"id": 203, "rule_resim": True, "status": "success", "portfolio_rule_version": "1"},
    ]
    assert is_version_already_resimulated(runs_v1_success) is False

    runs_normal = [
        {"id": 204, "rule_resim": False, "status": "success", "portfolio_rule_version": "2"},
    ]
    assert is_version_already_resimulated(runs_normal) is False

    candidates = [
        {"id": 10, "status": "simulated", "latest_is_run": {"id": 110, "status": "success", "trigger_type": "manual"}},
        {"id": 20, "status": "simulated", "latest_is_run": {"id": 120, "status": "success", "trigger_type": "manual"}},
    ]
    selected = select_versions_to_resim(
        candidates,
        statuses=["simulated"],
        completed_vids={10},
    )
    assert [v["id"] for v in selected] == [20], "Version 10 đã có run v2 thành công phải bị bỏ qua"


def test_publish_self_correlation_only_on_gate_pass():
    assert should_publish_self_correlation("success", True) is True

    assert should_publish_self_correlation("success", False) is False

    assert should_publish_self_correlation("success", None) is False

    assert should_publish_self_correlation("failed", True) is False
    assert should_publish_self_correlation("failed", False) is False

    event = build_self_correlation_event(
        run_id=999,
        alpha_id=88,
        user_id=7,
        sharpe=1.65,
        universe="TOP500",
        anchor_date="2026-11-01",
        commit=True,
        request_id="req-uuid-test",
    )
    assert event["event_type"] == "self_correlation.requested"
    assert event["run_id"] == 999
    assert event["alpha_id"] == 88
    assert event["requested_by"] == 7
    assert event["commit"] is True
    assert event["request_id"] == "req-uuid-test"
    assert event["candidate"] == {
        "sharpe": 1.65,
        "universe": "TOP500",
        "anchor_date": "2026-11-01",
    }


class MockDbClient:
    def __init__(self, run_results=None):
        self.inserted_runs: list[dict[str, Any]] = []
        self.run_results = run_results or {}

    def create_resim_run(self, **kwargs) -> int:
        self.inserted_runs.append(kwargs)
        return 9000 + len(self.inserted_runs)

    def get_run_statuses(self, run_ids: list[int]) -> dict[int, str]:
        return {rid: self.run_results.get(rid, {}).get("status", "success") for rid in run_ids}

    def get_run_gate_results(self, run_ids: list[int]) -> dict[int, dict[str, Any]]:
        return {
            rid: self.run_results.get(
                rid,
                {"status": "success", "is_gate_pass": True, "sharpe": 1.5, "anchor_date": "2026-10-01", "universe": "TOP500", "user_id": 1, "alpha_id": 10},
            )
            for rid in run_ids
        }


class MockKafkaClient:
    def __init__(self):
        self.published_messages: list[tuple[str, str, dict[str, Any]]] = []

    def publish(self, topic: str, key: str, value: dict[str, Any]) -> None:
        self.published_messages.append((topic, key, value))


def test_dry_run_does_not_write_db_or_kafka(tmp_path: Path):
    mock_db = MockDbClient()
    mock_kafka = MockKafkaClient()
    output_file = tmp_path / "rule_resim.jsonl"

    batch = [
        {
            "id": 11,
            "status": "simulated",
            "alpha_id": 101,
            "user_id": 5,
            "raw_code": "close",
            "parameters": {
                "artifact": {"type": "fast_expr", "dsl_version": "v1.0"},
                "diagnostics": [],
                "is_valid": True,
                "fingerprint": "fp11",
                "compiled_at": "2026-11-01",
            },
            "latest_is_run": {
                "id": 501,
                "master_id": None,
                "universe": "TOP500",
                "backtest_start_date": "2020-01-01",
                "backtest_end_date": "2025-01-01",
                "settings": {"decay": 4},
                "created_by": 5,
            },
        }
    ]

    results = dispatch_batch(
        batch=batch,
        db_client=mock_db,
        kafka_client=mock_kafka,
        dry_run=True,
    )

    assert len(mock_db.inserted_runs) == 0, "--dry-run không được ghi DB"
    assert len(mock_kafka.published_messages) == 0, "--dry-run không được phát Kafka"
    assert len(results) == 1
    assert results[0]["alpha_id"] == 11
    assert results[0]["old_run_id"] == 501
    assert results[0]["status"] == "dry_run"


def test_stops_when_less_than_30_mins_to_night_slot():
    assert QUIET_HOURS_START == dt.time(18, 45)
    assert QUIET_HOURS_END == dt.time(8, 0)

    t_1844 = dt.datetime(2026, 11, 5, 18, 44, 0, tzinfo=VN_TZ)
    assert should_stop_for_night_slot(t_1844) is False

    t_1845 = dt.datetime(2026, 11, 5, 18, 45, 0, tzinfo=VN_TZ)
    assert should_stop_for_night_slot(t_1845) is True

    t_2359 = dt.datetime(2026, 11, 5, 23, 59, 0, tzinfo=VN_TZ)
    assert should_stop_for_night_slot(t_2359) is True

    t_0030 = dt.datetime(2026, 11, 6, 0, 30, 0, tzinfo=VN_TZ)
    assert should_stop_for_night_slot(t_0030) is True

    t_0759 = dt.datetime(2026, 11, 6, 7, 59, 0, tzinfo=VN_TZ)
    assert should_stop_for_night_slot(t_0759) is True

    t_0800 = dt.datetime(2026, 11, 6, 8, 0, 0, tzinfo=VN_TZ)
    assert should_stop_for_night_slot(t_0800) is False

    assert should_stop_for_night_slot(dt.datetime(2026, 11, 5, 11, 44, 0, tzinfo=dt.timezone.utc)) is False
    assert should_stop_for_night_slot(dt.datetime(2026, 11, 5, 11, 45, 0, tzinfo=dt.timezone.utc)) is True
    assert should_stop_for_night_slot(dt.datetime(2026, 11, 5, 16, 59, 0, tzinfo=dt.timezone.utc)) is True
    assert should_stop_for_night_slot(dt.datetime(2026, 11, 5, 17, 30, 0, tzinfo=dt.timezone.utc)) is True
    assert should_stop_for_night_slot(dt.datetime(2026, 11, 6, 0, 59, 0, tzinfo=dt.timezone.utc)) is True
    assert should_stop_for_night_slot(dt.datetime(2026, 11, 6, 1, 0, 0, tzinfo=dt.timezone.utc)) is False


def test_extract_artifact_wrapper_and_validation():
    wrapper_valid = {
        "artifact": {"dsl_version": "v1.0", "operator_registry_version": "v1.0", "type": "fast_expr"},
        "diagnostics": [],
        "is_valid": True,
        "fingerprint": "abc123xyz",
        "compiled_at": "2026-11-01T10:00:00",
    }
    extracted = extract_artifact(wrapper_valid)
    assert extracted is not None
    assert extracted["dsl_version"] == "v1.0"
    assert extracted["type"] == "fast_expr"

    wrapper_invalid = dict(wrapper_valid, is_valid=False)
    assert extract_artifact(wrapper_invalid) is None

    wrapper_no_dsl = {
        "artifact": {"type": "fast_expr"},
        "diagnostics": [],
        "is_valid": True,
    }
    assert extract_artifact(wrapper_no_dsl) is None

    assert extract_artifact(None) is None
    assert extract_artifact({}) is None
    assert extract_artifact("not_a_json") is None


def test_invalid_or_missing_artifact_recorded_to_jsonl_and_not_dispatched(tmp_path: Path):
    mock_db = MockDbClient()
    mock_kafka = MockKafkaClient()
    output_file = tmp_path / "rule_resim.jsonl"

    candidates = [
        {
            "id": 99,
            "status": "simulated",
            "alpha_id": 999,
            "user_id": 1,
            "raw_code": "alpha_bad",
            "parameters": {"artifact": {"broken": True}, "is_valid": False},
            "latest_is_run": {
                "id": 888,
                "master_id": None,
                "universe": "TOP500",
                "backtest_start_date": "2020-01-01",
                "backtest_end_date": "2025-01-01",
                "settings": {},
                "created_by": 1,
            },
        }
    ]

    results = run_resim_workflow(
        candidates=candidates,
        statuses=["simulated"],
        batch_size=1,
        dry_run=False,
        db_client=mock_db,
        kafka_client=mock_kafka,
        output_jsonl_path=str(output_file),
        now_fn=lambda: dt.datetime(2026, 11, 5, 14, 0, tzinfo=VN_TZ),
        poll_interval_seconds=0.01,
        max_wait_seconds=1.0,
    )

    assert len(mock_db.inserted_runs) == 0
    assert len(mock_kafka.published_messages) == 0

    assert len(results) == 1
    assert results[0]["alpha_id"] == 99
    assert results[0]["new_run_id"] is None
    assert results[0]["status"] == "invalid_artifact"

    lines = [json.loads(line) for line in output_file.read_text().splitlines() if line]
    assert len(lines) == 1
    assert lines[0]["alpha_id"] == 99
    assert lines[0]["new_run_id"] is None
    assert lines[0]["status"] == "invalid_artifact"


def test_dispatch_batch_live_flow_and_jsonl(tmp_path: Path):
    mock_db = MockDbClient(
        run_results={
            9001: {
                "status": "success",
                "is_gate_pass": True,
                "sharpe": 1.75,
                "universe": "TOP500",
                "anchor_date": "2026-10-15",
                "user_id": 5,
                "alpha_id": 11,
            },
            9002: {
                "status": "success",
                "is_gate_pass": False,
                "sharpe": 0.40,
                "universe": "TOP500",
                "anchor_date": "2026-10-15",
                "user_id": 6,
                "alpha_id": 12,
            },
        }
    )
    mock_kafka = MockKafkaClient()
    output_file = tmp_path / "rule_resim.jsonl"

    candidates = [
        {
            "id": 11,
            "status": "simulated",
            "alpha_id": 101,
            "user_id": 5,
            "raw_code": "alpha_11",
            "parameters": {
                "artifact": {"type": "fast_expr", "dsl_version": "v1.0"},
                "diagnostics": [],
                "is_valid": True,
                "fingerprint": "fp11",
                "compiled_at": "2026-11-01",
            },
            "latest_is_run": {
                "id": 501,
                "master_id": None,
                "universe": "TOP500",
                "backtest_start_date": "2020-01-01",
                "backtest_end_date": "2025-01-01",
                "settings": {"decay": 4},
                "created_by": 5,
            },
        },
        {
            "id": 12,
            "status": "live",
            "alpha_id": 102,
            "user_id": 6,
            "raw_code": "alpha_12",
            "parameters": {
                "artifact": {"type": "fast_expr", "dsl_version": "v1.0"},
                "diagnostics": [],
                "is_valid": True,
                "fingerprint": "fp12",
                "compiled_at": "2026-11-01",
            },
            "latest_is_run": {
                "id": 502,
                "master_id": None,
                "universe": "TOP500",
                "backtest_start_date": "2020-01-01",
                "backtest_end_date": "2025-01-01",
                "settings": {"decay": 2},
                "created_by": 6,
            },
        },
    ]

    all_results = run_resim_workflow(
        candidates=candidates,
        statuses=["simulated", "live"],
        batch_size=2,
        dry_run=False,
        db_client=mock_db,
        kafka_client=mock_kafka,
        output_jsonl_path=str(output_file),
        now_fn=lambda: dt.datetime(2026, 11, 5, 14, 0, tzinfo=VN_TZ),
        poll_interval_seconds=0.01,
        max_wait_seconds=1.0,
    )

    assert len(mock_db.inserted_runs) == 2
    assert mock_db.inserted_runs[0]["trigger_type"] == "rule_resim"
    assert mock_db.inserted_runs[0]["alpha_id"] == 11
    assert mock_db.inserted_runs[1]["alpha_id"] == 12

    sim_created_events = [m for m in mock_kafka.published_messages if m[0] == "simulation.jobs.created"]
    assert len(sim_created_events) == 2
    assert sim_created_events[0][1] == "9001"
    assert sim_created_events[0][2]["event_type"] == "simulation.created"
    assert sim_created_events[0][2]["simulation_id"] == "9001"
    assert sim_created_events[0][2]["data"]["universe"] == "TOP500"
    assert sim_created_events[0][2]["data"]["artifact"] == {"type": "fast_expr", "dsl_version": "v1.0"}
    assert sim_created_events[0][2]["data"]["artifact"]["dsl_version"] == "v1.0"

    sc_events = [m for m in mock_kafka.published_messages if m[0] == "simulation.self_correlation.jobs"]
    assert len(sc_events) == 1
    assert sc_events[0][1] == "9001"
    assert sc_events[0][2]["event_type"] == "self_correlation.requested"
    assert sc_events[0][2]["run_id"] == 9001
    assert sc_events[0][2]["candidate"]["sharpe"] == 1.75

    assert output_file.exists()
    lines = [json.loads(line) for line in output_file.read_text().splitlines() if line]
    assert len(lines) == 2
    assert lines[0]["alpha_id"] == 11
    assert lines[0]["old_run_id"] == 501
    assert lines[0]["new_run_id"] == 9001
    assert lines[0]["status"] == "success"

    assert lines[1]["alpha_id"] == 12
    assert lines[1]["old_run_id"] == 502
    assert lines[1]["new_run_id"] == 9002
    assert lines[1]["status"] == "success"


def test_dispatch_batch_timeout_halts_workflow_and_records_hanging_runs(tmp_path: Path):
    mock_db = MockDbClient(
        run_results={
            9001: {"status": "running"},
            9002: {"status": "queued"},
        }
    )
    mock_kafka = MockKafkaClient()
    output_file = tmp_path / "rule_resim.jsonl"

    candidates = [
        {
            "id": 1,
            "status": "simulated",
            "alpha_id": 101,
            "user_id": 5,
            "parameters": {"artifact": {"dsl_version": "v1.0"}},
            "latest_is_run": {"id": 501, "universe": "TOP500", "backtest_start_date": "2020-01-01", "backtest_end_date": "2025-01-01", "settings": {}},
        },
        {
            "id": 2,
            "status": "simulated",
            "alpha_id": 102,
            "user_id": 6,
            "parameters": {"artifact": {"dsl_version": "v1.0"}},
            "latest_is_run": {"id": 502, "universe": "TOP500", "backtest_start_date": "2020-01-01", "backtest_end_date": "2025-01-01", "settings": {}},
        },
    ]

    results = run_resim_workflow(
        candidates=candidates,
        statuses=["simulated"],
        batch_size=1,
        dry_run=False,
        db_client=mock_db,
        kafka_client=mock_kafka,
        output_jsonl_path=str(output_file),
        now_fn=lambda: dt.datetime(2026, 11, 5, 14, 0, tzinfo=VN_TZ),
        poll_interval_seconds=0.001,
        max_wait_seconds=0.01,
    )

    assert len(mock_db.inserted_runs) == 1
    assert mock_db.inserted_runs[0]["alpha_id"] == 1

    assert len(results) == 1
    assert results[0]["alpha_id"] == 1
    assert results[0]["new_run_id"] == 9001
    assert results[0]["status"] == "running"

    lines = [json.loads(line) for line in output_file.read_text().splitlines() if line]
    assert len(lines) == 1
    assert lines[0]["alpha_id"] == 1
    assert lines[0]["new_run_id"] == 9001
    assert lines[0]["status"] == "running"


def test_create_resim_run_jsonb_parameter_uses_adapter_and_cast():
    db = RealDbClient("postgresql://test:test@localhost:5432/test")
    mock_conn = MagicMock()
    mock_cur = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cur
    db._conn = mock_conn

    mock_cur.fetchone.return_value = (777,)
    new_id = db.create_resim_run(
        alpha_id=42,
        anchor_date="2024-12-31",
        old_run_id=None,
    )
    assert new_id == 777

    insert_call = [call for call in mock_cur.execute.call_args_list if "INSERT INTO alpha_runs" in call[0][0]][0]
    query_sql, params = insert_call[0][0], insert_call[0][1]
    assert "rule_resim" in query_sql
    assert "master_id" not in query_sql
    assert "created_by" not in query_sql

    mock_cur.reset_mock()
    mock_cur.fetchone.return_value = (888,)
    new_id_copy = db.create_resim_run(
        alpha_id=42,
        old_run_id=555,
    )
    assert new_id_copy == 888
    copy_call = [call for call in mock_cur.execute.call_args_list if "INSERT INTO alpha_runs" in call[0][0]][0]
    assert "WHERE id = %s" in copy_call[0][0]
    assert "rule_resim" in copy_call[0][0]
    assert "master_id" not in copy_call[0][0]
    assert "created_by" not in copy_call[0][0]
    assert copy_call[0][1] == (555,)


def test_get_db_dsn_from_env_no_hardcoded_passwords(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("POSTGRES_DSN", raising=False)
    monkeypatch.delenv("DB_DSN", raising=False)

    with pytest.raises(ValueError, match="Missing database DSN in environment"):
        get_db_dsn()

    monkeypatch.setenv("DATABASE_URL", "postgresql://custom_user:custom_pass@pg:5432/testdb")
    assert get_db_dsn() == "postgresql://custom_user:custom_pass@pg:5432/testdb"


def test_parse_args_cli():
    args = parse_args(["--statuses", "simulated,live", "--limit", "50", "--dry-run", "--versions", "1,2,3"])
    assert args.statuses == "simulated,live"
    assert args.limit == 50
    assert args.dry_run is True
    assert args.versions == "1,2,3"


def test_workflow_halts_when_night_slot_approaches(tmp_path: Path):
    mock_db = MockDbClient()
    mock_kafka = MockKafkaClient()
    output_file = tmp_path / "rule_resim.jsonl"

    candidates = [
        {
            "id": 1,
            "status": "simulated",
            "alpha_id": 101,
            "user_id": 5,
            "raw_code": "a1",
            "parameters": {"artifact": {"dsl_version": "v1.0"}},
            "latest_is_run": {"id": 501, "master_id": None, "universe": "TOP500", "backtest_start_date": "2020-01-01", "backtest_end_date": "2025-01-01", "settings": {}},
        },
        {
            "id": 2,
            "status": "simulated",
            "alpha_id": 102,
            "user_id": 6,
            "raw_code": "a2",
            "parameters": {"artifact": {"dsl_version": "v1.0"}},
            "latest_is_run": {"id": 502, "master_id": None, "universe": "TOP500", "backtest_start_date": "2020-01-01", "backtest_end_date": "2025-01-01", "settings": {}},
        },
    ]

    call_count = 0
    def time_progression():
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return dt.datetime(2026, 11, 5, 18, 0, tzinfo=VN_TZ)
        return dt.datetime(2026, 11, 5, 18, 50, tzinfo=VN_TZ)

    results = run_resim_workflow(
        candidates=candidates,
        statuses=["simulated"],
        batch_size=1,
        dry_run=True,
        db_client=mock_db,
        kafka_client=mock_kafka,
        output_jsonl_path=str(output_file),
        now_fn=time_progression,
    )

    assert len(results) == 1
    assert results[0]["alpha_id"] == 1
