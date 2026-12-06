import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "loadtest/scripts/e2e_report.py"
sys.path.insert(0, str(REPO_ROOT / "loadtest/scripts"))

from e2e_report import build_stages, cold_starts, linear_coefficient, stage_stats  # noqa: E402

T0 = datetime(2026, 11, 19, 10, 0, 0, tzinfo=timezone.utc)
HALF_HOUR = (1, T0, T0 + timedelta(minutes=30))


def run(created_s, wait_s, run_s, status="success"):
    c = T0 + timedelta(seconds=created_s)
    if wait_s is None:
        return {"status": status, "created_at": c, "started_at": None, "ended_at": None}
    s = c + timedelta(seconds=wait_s)
    return {"status": status, "created_at": c, "started_at": s, "ended_at": s + timedelta(seconds=run_s)}


def test_stage_stats_basic():
    runs = [run(10, 0, 60), run(100, 10, 60), run(200, 20, 60)]
    [st] = stage_stats(runs, [HALF_HOUR])
    assert st["n"] == 1
    assert st["completed"] == 3
    assert st["per_hour"] == 3 / 0.5
    assert st["queue_p50"] == 10
    assert st["run_p50"] == 60
    assert st["e2e_p50"] == 70


def test_unfinished_run_counts_as_timeout():
    runs = [run(10, 0, 60), run(50, None, 0, status="running")]
    [st] = stage_stats(runs, [HALF_HOUR])
    assert st["timeout"] == 1
    assert st["completed"] == 1
    assert st["queue_p50"] == 0


def test_failed_run_counted():
    [st] = stage_stats([run(10, 0, 60), run(20, 5, 3, status="failed")], [HALF_HOUR])
    assert st["failed"] == 1
    assert st["completed"] == 1


def test_run_assigned_by_created_at_window():
    stages = [(1, T0, T0 + timedelta(minutes=30)), (3, T0 + timedelta(minutes=30), T0 + timedelta(minutes=60))]
    sts = stage_stats([run(10, 0, 60), run(1900, 0, 60), run(2000, 0, 60)], stages)
    assert [s["completed"] for s in sts] == [1, 2]


def test_linear_coefficient():
    assert linear_coefficient({1: 40, 2: 76, 3: 108}) == pytest.approx({1: 1.0, 2: 0.95, 3: 0.9})


def _samples(rows):
    return [{"ts": T0 + timedelta(seconds=t), "desired": d, "ready": r} for t, d, r in rows]


def test_cold_start_from_samples():
    s = _samples([(-15, 2, 2), (0, 3, 2), (15, 3, 2), (30, 3, 2), (45, 3, 3)])
    assert cold_starts(s) == [45.0]


def test_build_stages_clipped_to_run_end():
    starts = [(1, T0), (3, T0 + timedelta(minutes=30)), (6, T0 + timedelta(minutes=60))]
    end = T0 + timedelta(minutes=45)
    st = build_stages(starts, 1800, end)
    assert st == [(1, T0, T0 + timedelta(minutes=30)), (3, T0 + timedelta(minutes=30), end)]


def test_build_stages_last_stage_uses_stage_seconds():
    starts = [(1, T0), (3, T0 + timedelta(minutes=30))]
    st = build_stages(starts, 1800, T0 + timedelta(hours=3))
    assert st[-1] == (3, T0 + timedelta(minutes=30), T0 + timedelta(minutes=60))


def test_report_has_tables_and_figure(tmp_path):
    (tmp_path / "runs.csv").write_text(
        "id,status,created_at,started_at,ended_at\n"
        "1,success,2026-11-19T10:01:00Z,2026-11-19T10:01:10Z,2026-11-19T10:02:10Z\n"
        "2,failed,2026-11-19T10:05:00Z,2026-11-19T10:05:05Z,2026-11-19T10:05:07Z\n"
        "3,running,2026-11-19T10:40:00Z,2026-11-19T10:40:30Z,\n"
    )
    (tmp_path / "samples.csv").write_text(
        "ts,desired_replicas,ready_replicas,queued,running,kafka_lag\n"
        "2026-11-19T10:00:00Z,2,2,0,0,0\n"
        "2026-11-19T10:00:15Z,3,2,1,1,\n"
        "2026-11-19T10:01:00Z,3,3,0,2,4\n"
    )
    (tmp_path / "k6.log").write_text(
        'time="2026-11-19T10:00:00Z" level=info msg="E2E_STAGE 1 2026-11-19T10:00:00.000Z"\n'
        'time="2026-11-19T10:00:00Z" level=info msg="E2E_STAGE 3 2026-11-19T10:30:00.000Z"\n'
    )
    (tmp_path / "summary.json").write_text(json.dumps({"metrics": {
        "e2e_timeouts": {"values": {"count": 1}},
        "e2e_errors": {"values": {"count": 2}},
        "http_req_duration{endpoint:status}": {"values": {"p(99)": 123.4}},
    }}))
    out = tmp_path / "report.md"
    subprocess.run([sys.executable, str(SCRIPT), "--runs", str(tmp_path / "runs.csv"),
                    "--samples", str(tmp_path / "samples.csv"), "--k6-log", str(tmp_path / "k6.log"),
                    "--summary", str(tmp_path / "summary.json"), "--out", str(out),
                    "--stage-seconds", "1800", "--run-end", "2026-11-19T10:50:00Z"], check=True)
    md = out.read_text()
    assert "| N |" in md
    assert "samples.svg" in md
    assert "123.4" in md and "e2e_timeouts" in md
    svg = (tmp_path / "samples.svg").read_text()
    assert svg.startswith("<svg") and "polyline" in svg


def _cs(rows):
    return [{"ts": T0 + timedelta(seconds=t), "desired": d, "ready": r} for t, d, r in rows]


def test_cold_start_flap_is_not_counted():
    assert cold_starts(_cs([(0, 2, 2), (15, 3, 2), (30, 2, 2), (45, 3, 2)])) == []


def test_cold_start_ignores_kubectl_blip():
    rows = _cs([(0, 3, 2), (15, 4, 3), (30, None, None), (45, 4, 3), (60, 4, 4)])
    assert cold_starts(rows) == [45.0]


def test_cold_start_same_tick_catch_up():
    assert cold_starts(_cs([(0, 2, 2), (15, 3, 3)])) == [15.0]


def test_timeout_includes_run_finished_after_15_minutes_but_stays_in_percentiles():
    slow = run(10, 0, 1000)
    [st] = stage_stats([run(10, 0, 60), slow], [HALF_HOUR])
    assert st["timeout"] == 1
    assert st["completed"] == 2
    assert st["e2e_p95"] > 900


def test_report_without_stage_lines_says_so_and_missing_samples(tmp_path):
    (tmp_path / "runs.csv").write_text(
        "id,status,created_at,started_at,ended_at\n"
        "1,success,2026-11-19T10:01:00Z,2026-11-19T10:01:10Z,2026-11-19T10:02:10Z\n"
        "COPY 1\n"
        "garbage\n"
    )
    (tmp_path / "k6.log").write_text("nothing here\n")
    (tmp_path / "summary.json").write_text("{}")
    out = tmp_path / "report.md"
    subprocess.run([sys.executable, str(SCRIPT), "--runs", str(tmp_path / "runs.csv"),
                    "--samples", str(tmp_path / "missing.csv"), "--k6-log", str(tmp_path / "k6.log"),
                    "--summary", str(tmp_path / "summary.json"), "--out", str(out)], check=True)
    md = out.read_text()
    assert "E2E_STAGE" in md and "KHÔNG tìm thấy" in md
    assert "không có samples.csv — sampler không chạy" in md
    assert "dòng bỏ qua khi đọc runs.csv: 2" in md


def test_run_sh_invokes_sampler_via_bash_and_psql_quiet():
    sh = (REPO_ROOT / "loadtest/scripts/run.sh").read_text()
    assert 'bash "$HERE/e2e_sampler.sh"' in sh
    assert '"$HERE/e2e_sampler.sh"' not in sh.replace('bash "$HERE/e2e_sampler.sh"', "")
    assert "psql -q -U" in sh


def test_sampler_cleans_up_password_file_and_rejects_bad_chars():
    s = (REPO_ROOT / "loadtest/scripts/e2e_sampler.sh").read_text()
    assert "trap cleanup_kafka_conf EXIT" in s and "rm -f" in s
    assert "umask 077" in s and "$$" in s
    assert 'case "$pw" in' in s
