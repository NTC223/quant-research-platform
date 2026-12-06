import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "loadtest/k6/e2e_simulate.js"


def _text():
    return SCRIPT.read_text()


def _code():
    t = re.sub(r"/\*.*?\*/", "", _text(), flags=re.S)
    return "\n".join(re.sub(r"(^|\s)//.*$", "", line) for line in t.splitlines())


def test_never_submits():
    assert "/submit" not in _text()


def test_same_settings_as_baseline_close_top3000():
    code = _code()
    assert "close" in code
    assert "TOP3000" in code


def test_poll_every_5s_with_15_minute_cap_and_30s_rest():
    code = _code()
    assert "sleep(5)" in code
    assert "15 * 60" in code
    assert "sleep(30)" in code
    assert "e2e_timeouts" in code


def test_single_ramping_vus_scenario_stages_follow_levels_graceful_at_least_15m():
    code = _code()
    assert len(re.findall(r"executor:\s*[\"']([\w-]+)[\"']", code)) == 1
    assert re.search(r"executor:\s*[\"']ramping-vus[\"']", code)
    assert "constant-vus" not in code
    assert "E2E_LEVELS" in code and "E2E_STAGE_SECONDS" in code
    assert re.search(r"duration:\s*[\"']1s[\"']", code)
    assert "STAGE_S - 1" in code
    for key in ("gracefulStop", "gracefulRampDown"):
        stops = re.findall(key + r":\s*[\"'](\d+)m[\"']", code)
        assert stops, f"không thấy {key} dạng '<n>m'"
        assert all(int(x) >= 15 for x in stops)


def test_levels_validated_increasing_and_d_is_plain_iteration():
    code = _code()
    assert "throw new Error" in code and "USERS" in code
    assert "2 + exec.vu.iterationInInstance;" in code
    assert "WRAPS" not in code


def test_stage_marker_and_endpoint_tags():
    code = _code()
    assert "E2E_STAGE" in code
    for ep in ("create_alpha", "create_sim", "status", "result", "leaderboard"):
        assert f'"{ep}"' in code or f"'{ep}'" in code, ep


def test_status_errors_counted_separately_from_timeouts():
    code = _code()
    assert "e2e_errors" in code
    assert "E2E_ERR status" in code
    assert "e2eErrors.add(1)" in code
