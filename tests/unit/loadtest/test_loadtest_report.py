import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "loadtest/scripts/loadtest_report.py"
sys.path.insert(0, str(REPO_ROOT / "loadtest/scripts"))

from loadtest_report import (  # noqa: E402
    Ceiling,
    coldstart_buckets,
    find_ceiling,
    parse_steps,
    render_report,
    warnings,
)

ENDPOINTS = ["auth_me", "leaderboard", "community_topics", "community_posts", "alphas", "simulations", "catalog"]


def _summary(steps):
    metrics = {}
    for rate, p99, err, dropped in steps:
        sc = f"rps_{rate}"
        metrics[f"http_req_duration{{scenario:{sc},slo:1}}"] = {
            "values": {"p(50)": p99 / 4, "p(95)": p99 / 2, "p(99)": p99, "max": p99 * 2, "count": rate * 120}
        }
        metrics[f"http_req_failed{{scenario:{sc},slo:1}}"] = {"values": {"rate": err}}
        metrics[f"iterations{{scenario:{sc}}}"] = {"values": {"count": rate * 120}}
        metrics[f"dropped_iterations{{scenario:{sc}}}"] = {"values": {"count": dropped}}
        for ep in ENDPOINTS:
            metrics[f"http_req_duration{{scenario:{sc},endpoint:{ep}}}"] = {"values": {"p(99)": p99, "max": p99}}
    return {"metrics": metrics}


def test_parse_steps_sorts_and_computes_achieved_rps():
    s = parse_steps(_summary([(20, 100, 0, 0), (10, 50, 0, 0)]), step_seconds=120)
    assert [x.rate for x in s] == [10, 20]
    assert s[0].achieved_rps == pytest.approx(10.0)
    assert s[1].endpoint_p99_ms["leaderboard"] == 100


def test_parse_steps_skips_step_without_data():
    summ = _summary([(10, 50, 0, 0)])
    summ["metrics"]["iterations{scenario:rps_20}"] = {"values": {"count": 0}}
    assert [x.rate for x in parse_steps(summ, 120)] == [10]


def test_ceiling_is_last_step_before_p99_breach():
    s = parse_steps(_summary([(10, 50, 0, 0), (20, 200, 0, 0), (40, 650, 0, 0)]), 120)
    assert find_ceiling(s) == Ceiling(20, "slo_p99")


def test_ceiling_stops_on_error_rate():
    s = parse_steps(_summary([(10, 50, 0, 0), (20, 60, 0.02, 0)]), 120)
    assert find_ceiling(s) == Ceiling(10, "slo_err")


def test_dropped_step_invalidates_and_stops():
    s = parse_steps(_summary([(10, 50, 0, 0), (20, 60, 0, 7), (40, 70, 0, 0)]), 120)
    assert find_ceiling(s) == Ceiling(10, "dropped")


def test_no_step_passes():
    s = parse_steps(_summary([(10, 900, 0, 0)]), 120)
    assert find_ceiling(s) == Ceiling(None, "slo_p99")


def test_all_steps_pass_is_not_reached():
    s = parse_steps(_summary([(10, 50, 0, 0), (20, 60, 0, 0)]), 120)
    assert find_ceiling(s) == Ceiling(20, "not_reached")


def test_p99_exactly_at_slo_fails():
    s = parse_steps(_summary([(10, 500, 0, 0)]), 120)
    assert find_ceiling(s).rate is None


def _server(restarts=(2, 2), alphas=5000, alpha_runs=5000):
    return {
        "api_restarts_before": restarts[0],
        "api_restarts_after": restarts[1],
        "row_counts": {"users": 300, "alphas": alphas, "alpha_runs": alpha_runs, "community_posts": 200},
        "pg_connections_max": 14,
        "api_cpu_cores_max": 0.49,
        "api_throttled_ratio_max": 0.6,
        "api_mem_bytes_max": 300 * 1024 * 1024,
        "new_pod_started_at": [],
    }


def _meta(scenario, smoke_passed=True):
    return {
        "scenario": scenario,
        "target": "service",
        "target_url": "http://api-service.platform.svc.cluster.local:8000",
        "users": 50,
        "step_seconds": 120,
        "k6_node": "k8s-master-2",
        "started_at": "2026-10-19T20:00:00Z",
        "finished_at": "2026-10-19T20:14:00Z",
        "rollout_at": None,
        "smoke_passed": smoke_passed,
    }


def _coldstart_summary(buckets):
    metrics = {}
    for i, (p99, err) in buckets.items():
        metrics[f"http_req_duration{{bucket:{i}}}"] = {"values": {"p(99)": p99, "max": p99 * 1.5, "count": 50}}
        metrics[f"http_req_failed{{bucket:{i}}}"] = {"values": {"rate": err}}
    return {"metrics": metrics}


def test_warns_on_pod_restart():
    w = warnings({"target": "service"}, _server(restarts=(3, 4)), [])
    assert any("restart" in x for x in w)


def test_warns_when_db_nearly_empty():
    w = warnings({"target": "service"}, _server(alphas=12), [])
    assert any("gần rỗng" in x for x in w)


def test_warns_pod_target_shares_postgres():
    assert any("Postgres" in x for x in warnings({"target": "pod"}, _server(), []))


def test_warns_dropped_steps():
    steps = parse_steps(_summary([(10, 50, 0, 3)]), 120)
    assert any("dropped" in x for x in warnings({"target": "service"}, _server(), steps))


def test_coldstart_buckets_sorted_with_t_seconds():
    b = coldstart_buckets(_coldstart_summary({0: (40, 0.0), 12: (900, 0.3), 1: (45, 0.0)}))
    assert [x["t"] for x in b] == [0, 10, 120]
    assert b[2]["err_rate"] == 0.3


def test_render_ceiling_report_states_ceiling_and_table():
    md = render_report(_meta("ceiling"), _summary([(10, 50, 0, 0), (20, 700, 0, 0)]), _server())
    assert "Trần: **10 req/s**" in md and "slo_p99" in md
    assert "| 20 |" in md


def test_render_ceiling_report_none_passes():
    md = render_report(_meta("ceiling"), _summary([(10, 900, 0, 0)]), _server())
    assert "dưới nấc thấp nhất" in md


def test_render_smoke_failed_says_blocked():
    md = render_report(_meta("smoke", smoke_passed=False), {"metrics": {}}, _server())
    assert "Smoke ĐỎ" in md


def test_cli_writes_report(tmp_path):
    for name, obj in (("meta", _meta("ceiling")), ("summary", _summary([(10, 50, 0, 0)])), ("server", _server())):
        (tmp_path / f"{name}.json").write_text(json.dumps(obj))
    subprocess.run([sys.executable, str(SCRIPT), str(tmp_path)], check=True)
    assert "Trần" in (tmp_path / "report.md").read_text()


def test_render_ceiling_report_shows_health_baseline():
    summ = _summary([(10, 50, 0, 0)])
    summ["metrics"]["http_req_duration{scenario:baseline_health}"] = {"values": {"p(50)": 2.0, "p(99)": 9.5}}
    md = render_report(_meta("ceiling"), summ, _server())
    assert "Baseline `/health`" in md and "9.5" in md


def test_render_coldstart_anchors_buckets_to_wall_clock():
    meta = _meta("coldstart") | {"scenario_started_at": "2026-10-19T20:00:05Z", "rollout_at": "2026-10-19T20:02:05Z"}
    md = render_report(meta, _coldstart_summary({0: (40, 0.0), 12: (900, 0.3)}), _server())
    assert "t=0 lúc: 2026-10-19T20:00:05Z" in md and "| 120 |" in md


def test_header_lists_excluded_endpoints():
    meta = _meta("ceiling") | {"excluded_endpoints": "community_topics,community_posts"}
    md = render_report(meta, _summary([(10, 50, 0, 0)]), _server())
    assert "Endpoint loại khỏi workload: community_topics, community_posts" in md


from loadtest_report import step_cgroup, step_durations  # noqa: E402


def test_slo_breach_reported_over_dropped():
    s = parse_steps(_summary([(10, 1577, 0, 2)]), 120)
    assert find_ceiling(s) == Ceiling(None, "slo_p99")


def test_dropped_warning_does_not_blame_k6_only():
    steps = parse_steps(_summary([(10, 50, 0, 3)]), 120)
    w = " ".join(warnings({"target": "service"}, _server(), steps))
    assert "server chậm" in w


def test_warns_when_pods_replaced_mid_run():
    srv = _server() | {"api_pods_replaced": True}
    assert any("bị thay" in x for x in warnings({"target": "pod", "scenario": "ceiling"}, srv, []))
    assert not any("bị thay" in x for x in warnings({"target": "service", "scenario": "coldstart"}, srv, []))


def test_step_durations_truncates_aborted_last_step():
    meta = {"scenario_started_at": "2026-10-19T20:00:00Z", "finished_at": "2026-10-19T20:03:30Z",
            "step_seconds": 120, "rates": "10,20,40"}
    assert step_durations(meta) == {10: 120.0, 20: 30.0}


def test_achieved_rps_uses_real_duration():
    s = parse_steps(_summary([(20, 100, 0, 0)]), 120, durations={20: 30.0})
    assert s[0].achieved_rps == pytest.approx(20 * 120 / 30.0)


def test_step_cgroup_per_step_max_pod():
    txt = "\n".join([
        "1080 a 0 0 0", "1180 a 6000000000 1000 10",
        "1080 b 0 0 0", "1180 b 1000000000 1000 0",
        "1200 a 6000000000 1000 10", "1300 a 18000000000 2000 40",
    ])
    got = step_cgroup(txt, t0=1000.0, step_seconds=120, rates=[10, 20])
    assert got[10] == (pytest.approx(0.06), pytest.approx(0.01))
    assert got[20] == (pytest.approx(0.12), pytest.approx(0.03))


def test_render_table_has_cpu_and_throttle_columns():
    meta = _meta("ceiling") | {"scenario_started_at": "1970-01-01T00:16:40Z", "rates": "10"}
    txt = "1080 a 0 0 0\n1180 a 6000000000 1000 10\n"
    md = render_report(meta, _summary([(10, 50, 0, 0)]), _server(), cgroup_text=txt)
    assert "CPU pod" in md and "| 0.06 | 1% |" in md


from loadtest_report import coldstart_errors  # noqa: E402


def test_warns_near_empty_on_alpha_runs_table():
    assert any("alpha_runs=3" in x for x in warnings({"target": "service"}, _server(alpha_runs=3), []))


def test_render_never_prints_python_none():
    md = render_report(_meta("smoke"), {"metrics": {}}, {})
    assert "None" not in md
    srv = _server()
    srv["row_counts"]["community_posts"] = None
    assert "None" not in render_report(_meta("ceiling"), _summary([(10, 50, 0, 0)]), srv)


def test_pg_connections_api_vs_whole_db():
    srv = _server() | {"pg_connections_max": 12, "pg_connections_total_max": 80}
    md = render_report(_meta("ceiling"), _summary([(10, 50, 0, 0)]), srv)
    assert "Kết nối Postgres từ pod API max: 12" in md and "toàn DB max: 80" in md


def test_report_counts_token_requests_and_errors():
    summ = _summary([(10, 50, 0, 0)])
    summ["metrics"]["http_reqs{endpoint:token}"] = {"values": {"count": 120}}
    summ["metrics"]["http_req_failed{endpoint:token}"] = {"values": {"rate": 0.05}}
    summ["metrics"]["token_errors"] = {"values": {"count": 3}}
    md = render_report(_meta("ceiling"), summ, _server())
    assert "Token: 120 request, lỗi 5.00%, 3 iteration hỏng vì token" in md
    assert "token" in md.split("## Cảnh báo")[1]


def test_coldstart_errors_by_status():
    log = (
        'time="x" level=info msg="COLDSTART_ERR 2026-10-20T04:50:06.1Z 502" source=console\n'
        'time="x" level=info msg="COLDSTART_ERR 2026-10-20T04:50:06.2Z 0" source=console\n'
        'time="x" level=info msg="COLDSTART_ERR 2026-10-20T04:50:07.0Z 502" source=console\n'
    )
    assert coldstart_errors(log) == {"502": 2, "0": 1}


def test_render_coldstart_ready_delay_and_error_codes():
    meta = _meta("coldstart") | {"rollout_at": "2026-10-20T04:50:05Z", "scenario_started_at": "2026-10-20T04:48:03Z"}
    srv = _server() | {"new_pod_started_at": ["api-x: 2026-10-20T04:50:12.362993Z"]}
    log = 'msg="COLDSTART_ERR 2026-10-20T04:50:06.1Z 502"\n'
    md = render_report(meta, _coldstart_summary({0: (40, 0.0)}), srv, k6_log=log)
    assert "api-x sẵn sàng sau 7.4 s" in md
    assert "502×1" in md


def test_dropped_steps_note_rps_upper_bound():
    meta = _meta("ceiling") | {"max_vus": 500}
    md = render_report(meta, _summary([(10, 50, 0, 0), (20, 900, 0, 5)]), _server())
    assert "tối đa 4.2 rps" in md


def test_header_with_sparse_meta_never_prints_none():
    md = render_report({"scenario": "ceiling", "smoke_passed": True, "step_seconds": 5}, _summary([(5, 10, 0, 0)]), {})
    assert "None" not in md
