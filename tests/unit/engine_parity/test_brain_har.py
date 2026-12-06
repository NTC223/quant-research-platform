import json

import pytest

from engine_parity.alphas import AlphaSpec, DEFAULT_SETTINGS
from engine_parity.brain_har import HarMismatch, match_alphas, parse_har, to_result
from tests.unit.engine_parity.har_fixtures import (
    API,
    BRAIN_DEFAULT,
    YEARLY_PROPS,
    _alpha,
    _entry,
    _har,
    _pnl,
    _yearly,
)


def _spec(alpha_id, expression, **overrides):
    return AlphaSpec(id=alpha_id, round=1, expression=expression, settings={**DEFAULT_SETTINGS, **overrides}, isolates="x")


def test_parse_collects_alpha_pnl_and_yearly():
    har = _har(_alpha("abc", "rank(-returns)"), _pnl("abc", [["2019-01-02", 100.0]]),
               _yearly("abc", [["2019", 5.0, 20000000, 1555, 1556, 1.2936, 0.96, 0.0744, 0.0487, 0.000115, 0.23, "TRAIN"]]))
    (entry,) = parse_har(har)
    assert entry["brain_id"] == "abc" and entry["code"] == "rank(-returns)"
    assert entry["pnl"] == [["2019-01-02", 100.0]] and entry["yearly"]["properties"] == YEARLY_PROPS


def test_non_200_and_other_hosts_are_ignored():
    har = _har(_entry(f"{API}/alphas/abc", {}, status=401),
               _entry("https://example.com/alphas/abc", {"id": "abc"}),
               _entry(f"{API}/alphas/abc", {"id": "abc"}, method="PATCH"))
    assert parse_har(har) == []


def test_base64_content_is_decoded():
    import base64
    body = json.loads(_alpha("abc", "1")["response"]["content"]["text"])
    entry = {"request": {"url": f"{API}/alphas/abc", "method": "GET"},
             "response": {"status": 200, "content": {"encoding": "base64",
                                                      "text": base64.b64encode(json.dumps(body).encode()).decode()}}}
    assert parse_har(_har(entry))[0]["code"] == "1"


def test_ingest_duplicate_alpha_takes_last():
    har = _har(_alpha("abc", "1"), _pnl("abc", [["2019-01-02", 1.0]]), _pnl("abc", [["2019-01-02", 2.0]]))
    assert parse_har(har)[0]["pnl"] == [["2019-01-02", 2.0]]


def test_ingest_without_pnl_recordset():
    (entry,) = parse_har(_har(_alpha("abc", "1")))
    spec = _spec("R1-01", "1")
    result = to_result(spec, entry)
    assert result.daily == [] and result.provenance["has_daily"] is False


def test_match_uses_expression_and_settings():
    har = _har(_alpha("a1", "rank( -returns )"), _alpha("a2", "rank(-returns)", neutralization="SECTOR"))
    specs = [_spec("R1-04", "rank(-returns)"), _spec("R1-09", "rank(-returns)", neutralization="sector")]
    matched = match_alphas(parse_har(har), specs)
    assert matched["R1-04"]["brain_id"] == "a1" and matched["R1-09"]["brain_id"] == "a2"


def test_ingest_stops_when_settings_differ():
    har = _har(_alpha("a1", "rank(-returns)", neutralization="SUBINDUSTRY"))
    with pytest.raises(HarMismatch) as err:
        match_alphas(parse_har(har), [_spec("R1-04", "rank(-returns)")])
    assert "R1-04" in str(err.value) and "neutralization" in str(err.value)
    assert "SUBINDUSTRY" in str(err.value) and "MARKET" in str(err.value)


def test_ingest_stops_when_brain_window_is_not_the_expected_one():
    har = _har(_alpha("a1", "rank(-returns)", startDate="2018-01-01"))
    with pytest.raises(HarMismatch, match="startDate"):
        match_alphas(parse_har(har), [_spec("R1-04", "rank(-returns)")])


def test_alpha_in_har_with_unknown_expression_is_reported_not_dropped():
    har = _har(_alpha("a1", "rank(close)"))
    with pytest.raises(HarMismatch, match="rank\\(close\\)"):
        match_alphas(parse_har(har), [_spec("R1-04", "rank(-returns)")])


def test_two_har_alphas_matching_one_spec_take_the_last():
    har = _har(_alpha("a1", "rank(-returns)"), _alpha("a2", "rank(-returns)"))
    assert match_alphas(parse_har(har), [_spec("R1-04", "rank(-returns)")])["R1-04"]["brain_id"] == "a2"


def test_to_result_converts_cumulative_pnl_to_daily_and_maps_yearly():
    har = _har(_alpha("abc", "rank(-returns)"),
               _pnl("abc", [["2019-01-02", 100.0], ["2019-01-03", 70.0], ["2019-01-04", 150.0]]),
               _yearly("abc", [["2019", 150.0, 20000000, 1555, 1556, 1.2936, 0.96, 0.0744, 0.0487, 0.000115, 0.23, "TRAIN"]]))
    result = to_result(_spec("R1-04", "rank(-returns)"), parse_har(har)[0])
    assert result.side == "brain" and result.alpha_id == "R1-04"
    assert result.daily == [("2019-01-02", 100.0), ("2019-01-03", -30.0), ("2019-01-04", 80.0)]
    assert result.yearly[2019] == {"sharpe": 0.96, "turnover": 1.2936, "returns": 0.0744, "drawdown": 0.0487,
                                   "margin": 0.000115, "fitness": 0.23, "long_count": 1555, "short_count": 1556, "pnl": 150.0}
    assert result.summary["sharpe"] == 1.14 and result.summary["long_count"] == 1570
    assert result.provenance == {"brain_id": "abc", "has_daily": True, "window": ["2019-01-01", "2023-12-31"],
                                 "settings": {**BRAIN_DEFAULT}}


def test_nothing_secret_is_carried_into_results():
    entry = _alpha("abc", "1")
    entry["request"]["headers"] = [{"name": "Cookie", "value": "t=SECRET"}]
    result = to_result(_spec("R1-01", "1"), parse_har(_har(entry))[0])
    assert "SECRET" not in json.dumps([result.summary, result.provenance, result.yearly])


def test_match_uses_brain_expression_when_field_names_differ():
    spec = _spec("R22-01", "rank(total_debt)")
    spec = AlphaSpec(**{**spec.__dict__, "brain_expression": "rank(debt)"})
    entry = {
        "brain_id": "x",
        "code": "\trank(debt)",
        "settings": {
            "region": "USA", "universe": "TOP3000", "delay": 1, "decay": 0, "neutralization": "MARKET",
            "truncation": 0.08, "pasteurization": "ON", "nanHandling": "OFF", "testPeriod": "P1Y",
            "startDate": "2019-01-01", "endDate": "2023-12-31",
        },
    }
    assert match_alphas([entry], [spec])["R22-01"] is entry
