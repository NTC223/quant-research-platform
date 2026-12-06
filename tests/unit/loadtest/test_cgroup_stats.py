import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "loadtest/scripts"))

from cgroup_stats import cgroup_maxima, parse_samples  # noqa: E402


def test_cpu_is_max_rate_over_consecutive_samples_per_pod():
    s = parse_samples(
        "100 a 0 0 0\n105 a 1000000000 50 0\n110 a 3500000000 100 0\n"
        "100 b 0 0 0\n105 b 500000000 50 0\n"
    )
    m = cgroup_maxima(s)
    assert m["api_cpu_cores_max"] == pytest.approx(0.5)


def test_throttle_ratio_is_max_over_windows():
    s = parse_samples("100 a 0 0 0\n105 a 0 50 5\n110 a 0 100 30\n")
    assert cgroup_maxima(s)["api_throttled_ratio_max"] == pytest.approx(0.5)


def test_counter_reset_window_is_skipped():
    s = parse_samples("100 a 9000000000 900 10\n105 a 100 5 0\n110 a 600000100 55 0\n")
    m = cgroup_maxima(s)
    assert m["api_cpu_cores_max"] == pytest.approx(0.12)
    assert m["api_throttled_ratio_max"] == pytest.approx(0.0)


def test_no_usable_window_gives_none():
    assert cgroup_maxima(parse_samples("100 a 0 0 0\n")) == {
        "api_cpu_cores_max": None, "api_throttled_ratio_max": None}


def test_malformed_lines_ignored():
    s = parse_samples("garbage\n100 a 0 0 0\n\n105 a 500000000 50 0\n")
    assert cgroup_maxima(s)["api_cpu_cores_max"] == pytest.approx(0.1)
