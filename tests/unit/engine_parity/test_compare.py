import math

import pytest

from engine_parity.compare import WindowMismatch, compare_alpha, render_report
from engine_parity.results import AlphaResult

YEAR = {"sharpe": 1.0, "turnover": 1.3, "returns": 0.2, "drawdown": 0.05, "margin": 0.0003, "fitness": 0.5,
        "long_count": 1500, "short_count": 1500, "pnl": 10.0}


def _result(side, daily, yearly=None, window=("2019-01-01", "2023-12-31"), has_daily=True):
    provenance = {"window": list(window)}
    if side == "brain":
        provenance["has_daily"] = has_daily
    return AlphaResult(alpha_id="R1-04", side=side, daily=daily, yearly=yearly or {2019: dict(YEAR)},
                       summary=dict(YEAR), provenance=provenance)


def test_daily_correlation_on_common_days():
    ours = _result("ours", [("2019-01-02", 1.0), ("2019-01-03", 2.0), ("2019-01-04", 3.0), ("2019-01-07", 9.0)])
    brain = _result("brain", [("2019-01-02", 2.0), ("2019-01-03", 4.0), ("2019-01-04", 6.0)])
    row = compare_alpha(ours, brain)
    assert row["n_common_days"] == 3 and math.isclose(row["daily_corr"], 1.0, abs_tol=1e-12)
    assert row["days_only_ours"] == 1 and row["days_only_brain"] == 0


def test_perfectly_opposite_series_has_correlation_minus_one():
    ours = _result("ours", [("2019-01-02", 1.0), ("2019-01-03", 2.0), ("2019-01-04", 3.0)])
    brain = _result("brain", [("2019-01-02", 3.0), ("2019-01-03", 2.0), ("2019-01-04", 1.0)])
    assert math.isclose(compare_alpha(ours, brain)["daily_corr"], -1.0, abs_tol=1e-12)


def test_constant_series_gives_no_correlation_not_a_crash():
    ours = _result("ours", [("2019-01-02", 1.0), ("2019-01-03", 1.0)])
    brain = _result("brain", [("2019-01-02", 3.0), ("2019-01-03", 2.0)])
    assert compare_alpha(ours, brain)["daily_corr"] is None


def test_top_days_are_the_largest_absolute_differences():
    ours = _result("ours", [("2019-01-02", 1.0), ("2019-01-03", 50.0), ("2019-01-04", 3.0)])
    brain = _result("brain", [("2019-01-02", 1.0), ("2019-01-03", 5.0), ("2019-01-04", -7.0)])
    top = compare_alpha(ours, brain)["top_days"]
    assert [d["date"] for d in top[:2]] == ["2019-01-03", "2019-01-04"]
    assert top[0] == {"date": "2019-01-03", "ours": 50.0, "brain": 5.0, "diff": 45.0}


def test_yearly_table_carries_both_sides_and_the_difference():
    ours = _result("ours", [], yearly={2019: {**YEAR, "sharpe": 9.22, "long_count": 2187}})
    brain = _result("brain", [], yearly={2019: {**YEAR, "sharpe": 0.96, "long_count": 1555}}, has_daily=False)
    row = compare_alpha(ours, brain)
    assert row["has_daily"] is False and row["daily_corr"] is None
    assert row["yearly"][2019]["sharpe"] == {"ours": 9.22, "brain": 0.96, "diff": pytest.approx(8.26)}
    assert row["yearly"][2019]["long_count"]["diff"] == 632


def test_year_present_on_one_side_only_is_shown_not_dropped():
    ours = _result("ours", [], yearly={2019: dict(YEAR), 2020: dict(YEAR)})
    brain = _result("brain", [], yearly={2019: dict(YEAR)}, has_daily=False)
    assert compare_alpha(ours, brain)["yearly"][2020]["sharpe"] == {"ours": 1.0, "brain": None, "diff": None}


def test_compare_stops_on_window_mismatch():
    ours = _result("ours", [], window=("2020-01-01", "2024-12-31"))
    brain = _result("brain", [], has_daily=False)
    with pytest.raises(WindowMismatch, match="2020-01-01.*2019-01-01"):
        compare_alpha(ours, brain)


def test_report_lists_every_alpha_with_what_it_isolates():
    from engine_parity.alphas import AlphaSpec, DEFAULT_SETTINGS
    spec = AlphaSpec(id="R1-04", round=1, expression="rank(-returns)", settings=dict(DEFAULT_SETTINGS), isolates="mốc returns")
    ours = _result("ours", [("2019-01-02", 1.0), ("2019-01-03", 2.0), ("2019-01-04", 4.0)])
    brain = _result("brain", [("2019-01-02", 2.0), ("2019-01-03", 4.0), ("2019-01-04", 5.0)])
    text = render_report(1, "current", [compare_alpha(ours, brain)], [spec])
    assert "R1-04" in text and "rank(-returns)" in text and "mốc returns" in text
    assert "2019" in text and "đạt" not in text.lower() and "pass" not in text.lower()


def test_report_renders_up_to_20_top_divergent_days():
    import re
    from engine_parity.alphas import AlphaSpec, DEFAULT_SETTINGS
    spec = AlphaSpec(id="R1-04", round=1, expression="rank(-returns)", settings=dict(DEFAULT_SETTINGS), isolates="mốc returns")
    ours_daily = [(f"2019-01-{i:02d}", float(i) * 2.0) for i in range(1, 26)]
    brain_daily = [(f"2019-01-{i:02d}", float(i)) for i in range(1, 26)]
    ours = _result("ours", ours_daily)
    brain = _result("brain", brain_daily)
    row = compare_alpha(ours, brain)
    text = render_report(1, "current", [row], [spec])
    assert "#### 20 ngày lệch lớn nhất" in text
    section = text.split("#### 20 ngày lệch lớn nhất")[1]
    section_body = section.split("\n### ")[0]
    iso_dates = re.findall(r"\b\d{4}-\d{2}-\d{2}\b", section_body)
    assert len(iso_dates) == 20

